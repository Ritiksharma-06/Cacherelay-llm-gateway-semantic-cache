from __future__ import annotations

import asyncio
import socket
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openai import AsyncOpenAI, AuthenticationError, BadRequestError
from pydantic import SecretStr
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.schemas import ChatRequest
from app.cache.faq import WORKLOAD
from app.cache.identity import CacheKey, epoch_keys
from app.cache.semantic import SemanticCache
from app.coordination.limiter import RateLimiter, bucket_keys
from app.core.config import Settings
from app.core.lifespan import Resources
from app.db.identity import Authenticator, Identity, issue_key
from app.db.models import ApiKey, Tenant, TenantPolicy
from app.db.postgres import create_engine
from app.db.provision import provision
from app.db.redis import create_redis
from app.embeddings import DIM, VECTOR, VERSION
from app.gateway.service import Gateway
from app.main import create_app
from app.providers.base import Generation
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


INVALIDATE = "/v1/cache/invalidate"
EXACT = {"X-Cache-Mode": "exact"}
COLD = BODY | {"temperature": 0}


async def test_missing_faq_model_preserves_exact(
    migrated: Settings, approved: tuple[Account, Account, Account]
) -> None:
    config = migrated.model_copy(update={"semantic_model_dir": "missing-faq-directory"})
    async with replica(config) as (app, client):
        assert app.state.gateway.flight.semantic is None
        for expected in ("MISS", "EXACT_HIT"):
            response = await client.post(PATH, headers=approved[0].headers | EXACT, json=COLD)
            assert response.headers["x-cache-status"] == expected
        assert calls(app) == 1


async def test_faq_policy_and_reuse(
    migrated: Settings, approved: tuple[Account, Account, Account], resources: Resources
) -> None:
    first, second, other = approved
    a = "How do I export a report?"
    b = "What are the steps to export a report?"
    model = AsyncMock(version=VERSION)
    model.embed.return_value = VECTOR.pack(1, *([0.0] * (DIM - 1)))
    async with replica(migrated) as (app, client):
        service: Gateway = app.state.gateway
        assert service.flight.semantic is None

        async def send(account: Account, text: str, mode: str = "semantic") -> httpx.Response:
            return await client.post(
                PATH,
                headers=account.headers | {"X-Cache-Mode": mode},
                json=COLD | {"messages": [{"role": "user", "content": text}]},
            )

        assert (await send(first, a)).status_code == 403
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .values(semantic_workload=WORKLOAD, version=3)
                .where(
                    TenantPolicy.tenant_id.in_([first.identity.tenant_id, other.identity.tenant_id])
                )
            )
        index = "test" + first.identity.tenant_id.hex
        semantic = SemanticCache(service.flight.cache, model, 1, index, index + ":")
        try:
            await semantic.initialize()
            service.flight.semantic = semantic
            seed = await send(first, a)
            assert seed.headers["x-cache-status"] == "MISS"
            assert (await send(first, a)).headers["x-cache-status"] == "EXACT_HIT"
            hit = await send(first, b)
            assert hit.headers["x-cache-status"] == "SEMANTIC_HIT"
            assert hit.json()["choices"] == seed.json()["choices"]
            assert hit.json()["id"] != seed.json()["id"] and calls(app) == 1
            assert (await send(first, b, "off")).headers["x-cache-status"] == "BYPASS"
            assert (await send(first, b, "exact")).headers["x-cache-status"] == "MISS"
            assert (await send(first, "unapproved")).headers["x-cache-status"] == "MISS"
            assert model.embed.await_count == 2
            assert (await send(second, b)).headers["x-cache-status"] == "MISS"
            assert (await send(other, b)).headers["x-cache-status"] == "MISS"
            async with resources.sessions.begin() as session:
                await session.execute(
                    update(TenantPolicy)
                    .values(semantic_workload=None, version=4)
                    .where(TenantPolicy.tenant_id == first.identity.tenant_id)
                )
            assert (await send(first, a)).status_code == 403
        finally:
            await resources.redis.ft(index).dropindex(delete_documents=True)
            for account in approved:
                await resources.redis.delete(*bucket_keys(replace(account.identity, version=3)))


@pytest_asyncio.fixture
async def approved(
    accounts: tuple[Account, Account, Account],
    resources: Resources,
) -> AsyncIterator[tuple[Account, Account, Account]]:
    first, _, other = accounts
    tenants = [a.identity.tenant_id for a in [first, other]]
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id.in_(tenants))
            .values(version=2, exact_ttl_seconds=60, key_burst=150, tenant_burst=150)
        )
        await session.execute(
            update(ApiKey).where(ApiKey.id == first.identity.key_id).values(role="admin")
        )
    try:
        yield accounts
    finally:
        for tenant in tenants:
            await resources.redis.delete(
                *epoch_keys(tenant, "fake-chat"), epoch_keys(tenant, "openai-chat")[1]
            )


@pytest.mark.parametrize(
    ("failure", "status"), [("rejected", 400), ("unavailable", 503), ("timeout", 504)]
)
async def test_failed_generation_retains_miss(
    migrated: Settings, approved: tuple[Account, Account, Account], failure: str, status: int
) -> None:
    headers = approved[0].headers | EXACT
    async with replica(migrated) as (app, client):
        provider = app.state.gateway.providers["fake-chat"]
        assert isinstance(provider, FakeProvider)
        provider.failure = failure
        failed = await client.post(PATH, headers=headers, json=COLD)
        assert failed.status_code == status and failed.headers["x-cache-status"] == "MISS"
        metrics = (await client.get("/metrics")).text
        assert (
            f'cacherelay_requests_total{{cache="MISS",route="chat",status="{status}"}} 1.0'
            in metrics
        )
        assert 'cacherelay_cache_events_total{event="lookup_miss"} 1.0' in metrics
        provider.failure = "none"
        for expected in ("MISS", "EXACT_HIT"):
            result = await client.post(PATH, headers=headers, json=COLD)
            assert result.status_code == 200 and result.headers["x-cache-status"] == expected
        assert calls(app) == 2


async def test_malformed_upstream_and_independent_model_epochs(
    migrated: Settings,
    resources: Resources,
    approved: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = approved[0]
    configured = migrated.model_copy(
        update={
            "cacherelay_openai_api_key": SecretStr("test-upstream-credential"),
            "openai_model": "configured",
        }
    )
    attempts = 0

    async def upstream(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raw = (
            b'{"model":"configured-2026-01-01","choices":[{"index":0,'
            b'"message":{"role":"assistant","content":"answer"},"finish_reason":"stop"}]}'
        )
        if attempts == 1:
            raw = raw.replace(b'"stop"', b'"length","finish_reason":"stop"')
        return httpx.Response(200, content=raw)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", upstream)
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == admin.identity.tenant_id)
            .values(allowed_models=["fake-chat", "openai-chat"])
        )
    async with replica(configured) as (app, client):

        async def chat(alias: str, expected: str, status: int = 200) -> None:
            response = await client.post(
                PATH, headers=admin.headers | EXACT, json=COLD | {"model": alias}
            )
            assert response.status_code == status and response.headers["x-cache-status"] == expected

        await chat("openai-chat", "MISS", 503)
        await chat("openai-chat", "MISS")
        await chat("openai-chat", "EXACT_HIT")
        await chat("fake-chat", "MISS")
        for payload, expected in [
            ({"model": "fake-chat"}, "EXACT_HIT"),
            ({"scope": "tenant"}, "MISS"),
        ]:
            assert (
                await client.post(INVALIDATE, headers=admin.headers, json=payload)
            ).status_code == 204
            await chat("fake-chat", "MISS")
            await chat("openai-chat", expected)
        assert calls(app) == attempts == 3


@pytest.mark.parametrize("round_number", range(3))
async def test_burst_100(
    migrated: Settings,
    approved: tuple[Account, Account, Account],
    round_number: int,
) -> None:
    # Independent application lifespans, SQL and Redis pools, metrics and providers.
    config = migrated.model_copy(update={"fake_latency_ms": 800})
    assert config.cache_timeout_seconds == 0.1
    async with replica(config) as (a, left), replica(config) as (b, right), asyncio.timeout(15):
        barrier = asyncio.Barrier(100)

        async def send(client: AsyncClient) -> httpx.Response:
            await barrier.wait()
            return await client.post(PATH, headers=approved[0].headers | EXACT, json=COLD)

        responses = await asyncio.gather(
            *(send(client) for _ in range(50) for client in (left, right))
        )
        outcomes = Counter(r.headers["x-cache-status"] for r in responses)
        errors = Counter(r.json()["error"]["code"] for r in responses if r.status_code != 200)
        for client in (left, right):
            metrics = (await client.get("/metrics")).text
            print(
                [
                    line
                    for line in metrics.splitlines()
                    if line.startswith(
                        (
                            "cacherelay_cache_errors_total",
                            "cacherelay_singleflight_total",
                            "cacherelay_cache_events_total",
                            "cacherelay_provider_calls_total",
                        )
                    )
                ]
            )
        assert all(r.status_code == 200 for r in responses), (errors, outcomes)
        assert calls(a) + calls(b) == outcomes["MISS"] == 1
        assert outcomes["COALESCED"] > 0
        assert outcomes["COALESCED"] + outcomes["EXACT_HIT"] == 99
        assert len({r.headers["x-request-id"] for r in responses}) == 100
        assert len({r.json()["id"] for r in responses}) == 100
        assert all(r.json()["choices"] == responses[0].json()["choices"] for r in responses)
        print(f"Round {round_number + 1}, calls {(calls(a), calls(b))}, outcomes {dict(outcomes)}")


async def test_exact_scope_and_admin(
    migrated: Settings,
    resources: Resources,
    approved: tuple[Account, Account, Account],
) -> None:
    admin, member, other = approved
    async with replica(migrated) as (app, client):

        async def chat(account: Account, expected: str) -> httpx.Response:
            headers = account.headers | EXACT | {"X-Tenant-ID": str(admin.identity.tenant_id)}
            response = await client.post(PATH, headers=headers, json=COLD)
            assert response.status_code == 200
            assert response.headers["x-cache-status"] == expected
            return response

        for account in approved:
            first = await chat(account, "MISS")
            hit = await chat(account, "EXACT_HIT")
            assert first.json()["usage"] == hit.json()["usage"]
            assert first.json()["id"] != hit.json()["id"]
            assert hit.headers["x-provider"] == "fake"
        assert calls(app) == 3
        for body, headers, expected in [
            ({"scope": "tenant"}, {}, 401),
            ({"scope": "tenant"}, member.headers, 403),
            ({"model": "openai-chat"}, admin.headers, 403),
            ({"model": None}, admin.headers, 400),
            ({"scope": "tenant", "tenant_id": str(other.identity.tenant_id)}, admin.headers, 400),
            ({}, admin.headers, 400),
        ]:
            assert (
                await client.post(INVALIDATE, headers=headers, json=body)
            ).status_code == expected
        await chat(admin, "EXACT_HIT")
        wide, model = epoch_keys(admin.identity.tenant_id, "fake-chat")
        before = await resources.redis.mget(wide, model)
        for payload in [{"model": "fake-chat"}, {"scope": "tenant"}]:
            response = await client.post(INVALIDATE, headers=admin.headers, json=payload)
            assert response.status_code == 204
            await chat(admin, "MISS")
            await chat(member, "MISS")
            await chat(other, "EXACT_HIT")
            after = await resources.redis.mget(wide, model)
            assert (before[0] == after[0]) == ("model" in payload)
            assert (before[1] == after[1]) == ("scope" in payload)
            before = after
        assert calls(app) == 7
        metrics = (await client.get("/metrics")).text
        assert 'cache="EXACT_HIT"' in metrics
        assert 'cacherelay_cache_duration_seconds_count{operation="lookup"}' in metrics
        assert "same prompt" not in metrics and admin.token not in metrics
        assert str(admin.identity.tenant_id) not in metrics


async def test_hits_require_admission(
    migrated: Settings,
    resources: Resources,
    approved: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = approved[0]
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == admin.identity.tenant_id)
            .values(key_burst=2, key_rpm=1)
        )
    async with replica(migrated) as (app, client):
        headers = admin.headers | EXACT
        response = await client.post(PATH, headers=headers, json=COLD)
        assert response.headers["x-cache-status"] == "MISS"
        gateway: Gateway = app.state.gateway
        provider = gateway.providers["fake-chat"]
        assert isinstance(provider, FakeProvider)
        provider.failure = "unavailable"
        hit = await client.post(PATH, headers=headers, json=COLD)
        assert hit.headers["x-cache-status"] == "EXACT_HIT"
        snapshot = AsyncMock(side_effect=AssertionError)
        monkeypatch.setattr(gateway.flight.cache, "snapshot", snapshot)
        denied = await client.post(PATH, headers=headers, json=COLD)
        assert denied.status_code == 429
        assert (
            await client.post(INVALIDATE, headers=admin.headers, json={"scope": "tenant"})
        ).status_code == 429
        async with resources.sessions.begin() as session:
            await session.execute(
                update(ApiKey).where(ApiKey.id == admin.identity.key_id).values(status="revoked")
            )
        assert (await client.post(PATH, headers=headers, json=COLD)).status_code == 401
        snapshot.assert_not_awaited()
        assert calls(app) == 1


async def test_opt_out_and_policy_revocation(
    migrated: Settings,
    resources: Resources,
    approved: tuple[Account, Account, Account],
) -> None:
    admin = approved[0]
    async with replica(migrated) as (app, client):
        for extra, body in [({}, COLD), ({"X-Cache-Mode": "off"}, COLD), (EXACT, BODY)]:
            result = await client.post(PATH, headers=admin.headers | extra, json=body)
            assert result.headers["x-cache-status"] == "BYPASS"
        duplicate = [*admin.headers.items(), ("X-Cache-Mode", "exact"), ("X-Cache-Mode", "off")]
        assert (await client.post(PATH, headers=duplicate, json=COLD)).status_code == 400
        assert not await resources.redis.exists(*epoch_keys(admin.identity.tenant_id, "fake-chat"))
        for expected in ["MISS", "EXACT_HIT"]:
            response = await client.post(PATH, headers=admin.headers | EXACT, json=COLD)
            assert response.headers["x-cache-status"] == expected
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == admin.identity.tenant_id)
                .values(exact_ttl_seconds=0)
            )
        assert (
            await client.post(PATH, headers=admin.headers | EXACT, json=COLD)
        ).status_code == 403
        assert calls(app) == 4


async def test_cache_outage_after_admission(
    migrated: Settings,
    approved: tuple[Account, Account, Account],
) -> None:
    admin = approved[0]
    headers = admin.headers | EXACT
    unavailable = migrated.model_copy(
        update={
            "redis_url": SecretStr("redis://127.0.0.1:1/0"),
            "redis_connect_timeout_seconds": 0.15,
        }
    )
    async with replica(migrated) as (app, client), create_redis(unavailable) as down:
        gateway: Gateway = app.state.gateway
        cache = gateway.flight.cache
        first = await client.post(PATH, headers=headers, json=COLD)
        assert first.headers["x-cache-status"] == "MISS"
        healthy = cache.redis
        cache.redis = down
        response = await client.post(PATH, headers=headers, json=COLD)
        assert response.status_code == 200 and response.headers["x-cache-status"] == "BYPASS"
        assert (
            'cacherelay_cache_events_total{event="degraded"} 1.0'
            in (await client.get("/metrics")).text
        )
        rejected = await client.post(INVALIDATE, headers=admin.headers, json={"scope": "tenant"})
        assert rejected.status_code == 503
        assert rejected.json()["error"]["code"] == "cache_unavailable"
        cache.redis = healthy
        assert (await client.post(PATH, headers=headers, json=COLD)).headers[
            "x-cache-status"
        ] == "EXACT_HIT"
        gateway.limiter = RateLimiter(down)
        unavailable_hit = await client.post(PATH, headers=headers, json=COLD)
        assert unavailable_hit.status_code == 503
        assert unavailable_hit.json()["error"]["code"] == "limiter_unavailable"
        assert calls(app) == 2


async def test_parent_cancellation_joins_disconnect_watcher(
    migrated: Settings, approved: tuple[Account, Account, Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = approved[0].headers | EXACT
    started = asyncio.Event()
    async with replica(migrated) as (app, client), asyncio.timeout(5):
        gateway: Gateway = app.state.gateway
        provider = gateway.providers["fake-chat"]
        work: asyncio.Task[object] | None = None

        async def hang(body: ChatRequest) -> Generation:
            nonlocal work
            work = asyncio.current_task()
            started.set()
            await asyncio.Event().wait()
            raise AssertionError

        with monkeypatch.context() as patch:
            patch.setattr(provider, "complete", hang)
            parent = asyncio.create_task(client.post(PATH, headers=headers, json=COLD))
            await started.wait()
            watchers = [t for t in asyncio.all_tasks() if t.get_name() == "chat-disconnect"]
            assert len(watchers) == 1
            parent.cancel()
            with pytest.raises(asyncio.CancelledError):
                await parent
            assert work is not None and work.cancelled()
            assert not gateway.flight._pollers
            assert watchers[0].done()
        assert (await client.post(PATH, headers=headers, json=COLD)).headers[
            "x-cache-status"
        ] == "MISS"
        assert calls(app) == 1


async def test_http_disconnect_cancels_leader(
    migrated: Settings, approved: tuple[Account, Account, Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    started, cancelled, released = asyncio.Event(), asyncio.Event(), asyncio.Event()
    headers = approved[0].headers | EXACT

    async def hang(body: ChatRequest) -> Generation:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        raise AssertionError

    async with replica(migrated) as (app, local), asyncio.timeout(8):
        gateway: Gateway = app.state.gateway
        provider = gateway.providers["fake-chat"]
        release = gateway.flight.cache.release

        async def observe_release(key: CacheKey, token: str, deadline: float) -> None:
            await release(key, token, deadline)
            assert not await gateway.flight.cache.redis.exists(key.lease, key.entry)
            released.set()

        with socket.socket() as sock, monkeypatch.context() as patch:
            patch.setattr(provider, "complete", hang)
            patch.setattr(gateway.flight.cache, "release", observe_release)
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    lifespan="off",
                    log_config=None,
                    access_log=False,
                    timeout_graceful_shutdown=1,
                )
            )
            serving = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False
                ) as http:
                    pending = asyncio.create_task(http.post(PATH, headers=headers, json=COLD))
                    try:
                        await started.wait()
                    finally:
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                    await cancelled.wait()
                    await released.wait()
            finally:
                server.should_exit = True
                await serving

        assert not gateway.flight._pollers
        metrics = (await local.get("/metrics")).text
        assert "cacherelay_inflight 0.0" in metrics
        assert 'cacherelay_requests_total{cache="MISS",route="chat",status="499"} 1.0' in metrics
        assert (await local.post(PATH, headers=headers, json=COLD)).headers[
            "x-cache-status"
        ] == "MISS"
        assert calls(app) == 1
