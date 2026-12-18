from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openai import AsyncOpenAI, AuthenticationError, BadRequestError
from pydantic import SecretStr
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.coordination.limiter import RateLimiter, bucket_keys
from app.core.config import Settings
from app.core.lifespan import Resources
from app.db.identity import Authenticator, Identity, issue_key
from app.db.models import ApiKey, Tenant, TenantPolicy
from app.db.postgres import create_engine
from app.db.provision import provision
from app.db.redis import create_redis
from app.gateway.service import Gateway
from app.main import create_app
from app.providers.fake import FakeProvider
from app.providers.openai import OpenAIProvider

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]
PATH = "/v1/chat/completions"
BODY = {"model": "fake-chat", "messages": [{"role": "user", "content": "same prompt"}]}


@dataclass
class Account:
    token: str = field(repr=False)
    identity: Identity

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@pytest_asyncio.fixture
async def accounts(
    migrated: Settings,
    resources: Resources,
) -> AsyncIterator[tuple[Account, Account, Account]]:
    auth = Authenticator(resources.sessions)
    created: list[Account] = []

    async def register(token: str) -> Account:
        account = Account(token, await auth.authenticate(token))
        created.append(account)
        return account

    try:
        first = await register(await provision(migrated, "test", False))
        key, token = issue_key(first.identity.tenant_id)
        async with resources.sessions.begin() as session:
            session.add(key)
        second = await register(token)
        other = await register(await provision(migrated, "other", False))
        yield first, second, other
    finally:
        async with resources.sessions.begin() as session:
            ids = {a.identity.tenant_id for a in created}
            await session.execute(delete(Tenant).where(Tenant.id.in_(ids)))
        for account in created:
            for version in [1, 2]:
                await resources.redis.delete(
                    *bucket_keys(replace(account.identity, version=version))
                )


@asynccontextmanager
async def replica(settings: Settings) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield app, client


def calls(app: FastAPI) -> int:
    service: Gateway = app.state.gateway
    fake = service.providers["fake-chat"]
    assert isinstance(fake, FakeProvider)
    return fake.calls


async def test_official_sdk(
    migrated: Settings,
    accounts: tuple[Account, Account, Account],
) -> None:
    account = accounts[0]
    async with (
        replica(migrated) as (app, http),
        AsyncOpenAI(
            api_key=account.token,
            base_url="http://test/v1",
            http_client=http,
            max_retries=0,
        ) as client,
    ):
        models = await client.models.list()
        assert [model.id for model in models.data] == ["fake-chat"]
        for _ in range(2):
            raw = await client.chat.completions.with_raw_response.create(
                model="fake-chat",
                messages=[
                    {"role": "system", "content": "brief"},
                    {"role": "user", "content": "hello world"},
                ],
                temperature=0,
                max_tokens=1,
                stream=False,
            )
            assert raw.headers["x-cache-status"] == "BYPASS"
            assert raw.headers["x-model-alias"] == "fake-chat"
            assert raw.headers["x-provider"] == "fake"
            assert raw.headers["x-request-id"]
            result = raw.parse()
            assert result.object == "chat.completion" and result.model == "fake-v1"
            assert result.choices[0].message.role == "assistant"
            assert result.usage is not None and result.usage.total_tokens == 4
        assert calls(app) == 2
        with pytest.raises(BadRequestError):
            await client.chat.completions.create(
                model="fake-chat",
                messages=[{"role": "user", "content": "hi"}],
                stream=True,
            )
        with pytest.raises(AuthenticationError):
            await client.with_options(api_key="invalid").models.list()


async def test_tenant_scope_revocation_and_policy(
    migrated: Settings,
    resources: Resources,
    accounts: tuple[Account, Account, Account],
) -> None:
    first, second, other = accounts
    async with replica(migrated) as (app, client):
        for account in accounts:
            async with resources.sessions() as session:
                key = await session.get(ApiKey, account.identity.key_id)
                assert key is not None and len(key.key_digest) == 32
                assert account.token.encode() not in key.key_digest
        for bad in [
            "",
            "Basic x",
            "Bearer invalid",
            "Bearer cr_" + "0" * 16 + "." + "0" * 43,
            "Bearer " + first.token[:-4] + "....",
            "Bearer " + first.token[:-2] + ("ab" if not first.token.endswith("ab") else "cd"),
        ]:
            assert (
                await client.get("/v1/models", headers={"Authorization": bad})
            ).status_code == 401
        duplicate = [("Authorization", "Bearer " + a.token) for a in (first, other)]
        assert (await client.get("/v1/models", headers=duplicate)).status_code == 401
        assert (
            await client.post(PATH, headers=first.headers, json=BODY | {"tenant_id": "other"})
        ).status_code == 400
        assert (
            await client.post(PATH, headers=first.headers, json=BODY | {"model": "unknown"})
        ).status_code == 403
        assert calls(app) == 0
        a = await client.post(PATH, headers=first.headers, json=BODY)
        b = await client.post(PATH, headers=other.headers, json=BODY)
        assert a.status_code == b.status_code == 200
        assert a.json()["choices"] == b.json()["choices"]
        assert a.json()["id"] != b.json()["id"]
        assert a.headers["x-request-id"] != b.headers["x-request-id"]
        assert calls(app) == 2
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == first.identity.tenant_id)
                .values(allowed_models=["unconfigured"], version=2)
            )
            await session.execute(
                update(ApiKey)
                .where(ApiKey.id == second.identity.key_id)
                .values(revoked_at=datetime.now(UTC))
            )
        forged = first.headers | {"X-Tenant-ID": str(other.identity.tenant_id)}
        assert (await client.get("/v1/models", headers=forged)).json()["data"] == []
        assert (await client.post(PATH, headers=forged, json=BODY)).status_code == 403
        assert (await client.post(PATH, headers=second.headers, json=BODY)).status_code == 401
        assert (await client.post(PATH, headers=other.headers, json=BODY)).status_code == 200
        async with resources.sessions.begin() as session:
            await session.execute(
                update(Tenant)
                .where(Tenant.id == other.identity.tenant_id)
                .values(status="disabled")
            )
            await session.execute(
                update(ApiKey).where(ApiKey.id == first.identity.key_id).values(status="revoked")
            )
        assert (await client.get("/v1/models", headers=other.headers)).status_code == 403
        assert (await client.get("/v1/models", headers=first.headers)).status_code == 401
        assert calls(app) == 3


async def test_missing_policy_denies_access(
    migrated: Settings,
    resources: Resources,
    accounts: tuple[Account, Account, Account],
) -> None:
    first = accounts[0]
    async with resources.sessions.begin() as session:
        await session.execute(
            delete(TenantPolicy).where(TenantPolicy.tenant_id == first.identity.tenant_id)
        )
    async with replica(migrated) as (app, client):
        assert (await client.get("/v1/models", headers=first.headers)).status_code == 403
        assert (await client.post(PATH, headers=first.headers, json=BODY)).status_code == 403
        assert calls(app) == 0


async def test_concurrent_two_replicas(
    migrated: Settings,
    resources: Resources,
    accounts: tuple[Account, Account, Account],
) -> None:
    first, second, other = accounts
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == first.identity.tenant_id)
            .values(tenant_rpm=1, key_rpm=1, tenant_burst=5, key_burst=3)
        )
    async with replica(migrated) as (a, left), replica(migrated) as (b, right):
        responses = await asyncio.gather(
            *(
                client.post(PATH, headers=key.headers, json=BODY)
                for _ in range(8)
                for client in [left, right]
                for key in [first, second]
            )
        )
        assert all(r.status_code in (200, 429) for r in responses)
        assert sum(r.status_code == 200 for r in responses) == 5
        assert sorted(sum(r.status_code == 200 for r in responses[i::2]) for i in [0, 1]) == [2, 3]
        assert calls(a) + calls(b) == 5
        assert all(
            1 <= int(r.headers["retry-after"]) <= 60 for r in responses if r.status_code == 429
        )
        assert (await left.get("/v1/models", headers=second.headers)).status_code == 429
        assert (await right.post(PATH, headers=other.headers, json=BODY)).status_code == 200
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == first.identity.tenant_id)
                .values(version=2)
            )
        assert (await right.post(PATH, headers=second.headers, json=BODY)).status_code == 200


async def test_auth_pool_deadline_and_recovery(
    migrated: Settings,
    accounts: tuple[Account, Account, Account],
) -> None:
    limited = migrated.model_copy(
        update={
            "db_pool_size": 1,
            "db_max_overflow": 0,
            "db_pool_timeout_seconds": 3,
            "max_inflight_requests": 1,
            "request_timeout_seconds": 0.25,
        }
    )
    first = accounts[0]
    async with replica(limited) as (app, client):
        db: Resources = app.state.resources
        async with db.engine.connect(), asyncio.timeout(2):
            result = await client.post(PATH, headers=first.headers, json=BODY)
            assert result.status_code == 504
            assert calls(app) == 0
            assert not await db.redis.exists(*bucket_keys(first.identity))
        result = await client.post(PATH, headers=first.headers, json=BODY)
        assert result.status_code == 200
        assert calls(app) == 1


async def test_dependency_outages(
    migrated: Settings,
    accounts: tuple[Account, Account, Account],
) -> None:
    # Connect to closed loopback ports without interrupting the developer's stack.
    unavailable = migrated.model_copy(
        update={
            "redis_url": SecretStr("redis://127.0.0.1:1/0"),
            "database_url": SecretStr("postgresql+asyncpg://127.0.0.1:1/test"),
            "redis_connect_timeout_seconds": 0.15,
            "db_pool_timeout_seconds": 0.15,
        }
    )
    redis = create_redis(unavailable)
    engine = create_engine(unavailable)
    try:
        async with replica(migrated) as (app, client):
            gateway: Gateway = app.state.gateway
            auth, limiter = gateway.auth, gateway.limiter
            for authorizer, admission, code in [
                (auth, RateLimiter(redis), "limiter_unavailable"),
                (Authenticator(async_sessionmaker(engine)), limiter, "auth_unavailable"),
            ]:
                gateway.auth, gateway.limiter = authorizer, admission
                result = await client.post(PATH, headers=accounts[0].headers, json=BODY)
                assert result.status_code == 503
                assert result.json()["error"]["code"] == code
                assert calls(app) == 0
            gateway.auth, gateway.limiter = auth, limiter
            assert (
                await client.post(PATH, headers=accounts[0].headers, json=BODY)
            ).status_code == 200
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_openai_alias_policy_and_transport(
    migrated: Settings,
    resources: Resources,
    accounts: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, _, other = accounts
    configured = migrated.model_copy(
        update={"cacherelay_openai_api_key": SecretStr("test-upstream-credential")}
    )
    attempts = 0
    cookies: list[str | None] = []

    async def upstream(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        cookies.append(request.headers.get("cookie"))
        assert request.headers["authorization"] == "Bearer test-upstream-credential"
        if attempts > 1:
            return httpx.Response(429, text="private upstream error")
        return httpx.Response(
            200,
            headers={"Set-Cookie": "session=first-tenant; Path=/; Secure"},
            json={
                "model": "provider-model-version",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "hello"},
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", upstream)
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == first.identity.tenant_id)
            .values(allowed_models=["openai-chat"], version=2)
        )
    body = BODY | {"model": "openai-chat"}
    async with replica(configured) as (app, client):
        provider = app.state.gateway.providers["openai-chat"]
        assert isinstance(provider, OpenAIProvider)
        models = await client.get("/v1/models", headers=first.headers)
        assert [m["id"] for m in models.json()["data"]] == ["openai-chat"]
        denied = await client.post(PATH, headers=other.headers, json=body)
        assert denied.status_code == 403 and attempts == 0
        success = await client.post(PATH, headers=first.headers, json=body)
        assert success.status_code == 200
        assert success.headers["x-provider"] == "openai"
        assert success.json()["model"] == "provider-model-version"
        assert success.json()["usage"] is None
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == other.identity.tenant_id)
                .values(allowed_models=["openai-chat"], version=2)
            )
        failure = await client.post(PATH, headers=other.headers, json=body)
        assert failure.status_code == 503 and attempts == 2
        assert cookies == [None, None]
        assert not provider.client.cookies
        assert "private" not in failure.text
    assert provider.client.is_closed
