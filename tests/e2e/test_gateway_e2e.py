from __future__ import annotations

import asyncio
import logging
import socket
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openai import AsyncOpenAI, AuthenticationError, BadRequestError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.schemas import ChatRequest
from app.cache.exact import CoordinationTimeout
from app.cache.faq import WORKLOAD
from app.cache.identity import CacheKey, cache_key, epoch_keys
from app.cache.semantic import SemanticCache
from app.coordination.limiter import RateLimiter, bucket_keys
from app.core.config import Price, RouteRule, Settings
from app.core.lifespan import Resources
from app.db.identity import Authenticator, Identity, issue_key
from app.db.models import ApiKey, Tenant, TenantPolicy, UsageAttempt, UsageRequest
from app.db.postgres import create_engine
from app.db.provision import provision
from app.db.redis import create_redis
from app.embeddings import DIM, VECTOR, VERSION, EncodedVector
from app.gateway.service import Gateway
from app.main import create_app
from app.providers.base import Failure, Generation, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.telemetry import Metrics
from app.usage.events import Event, Recorder
from app.usage.store import Repository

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


async def test_postgres_rejected_login_fails_closed(
    migrated: Settings, accounts: tuple[Account, Account, Account]
) -> None:
    url = migrated.database_url.get_secret_value().replace(":local-only@", ":invalid-login@")
    engine = create_engine(migrated.model_copy(update={"database_url": SecretStr(url)}))
    try:
        async with replica(migrated) as (app, client):
            gateway: Gateway = app.state.gateway
            auth = gateway.auth
            gateway.auth = Authenticator(async_sessionmaker(engine))
            response = await client.post(PATH, headers=accounts[0].headers, json=BODY)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "auth_unavailable"
            assert calls(app) == 0
            gateway.auth = auth
            assert (
                await client.post(PATH, headers=accounts[0].headers, json=BODY)
            ).status_code == 200
    finally:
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
                "model": configured.openai_model + "-2026-01-01",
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
        assert success.json()["model"] == configured.openai_model + "-2026-01-01"
        assert success.json()["usage"] is None
        async with resources.sessions.begin() as session:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == other.identity.tenant_id)
                .values(allowed_models=["openai-chat"], version=2)
            )
        failure = await client.post(PATH, headers=other.headers, json=body)
        # One successful call, then one rate-limited call plus its bounded retry.
        assert failure.status_code == 503 and attempts == 3
        assert cookies == [None, None, None]
        assert not provider.client.cookies
        assert "private" not in failure.text
    assert provider.client.is_closed


INVALIDATE = "/v1/cache/invalidate"
EXACT = {"X-Cache-Mode": "exact"}
COLD = BODY | {"temperature": 0}


async def test_provision_configured_alias(migrated: Settings, resources: Resources) -> None:
    config = migrated.model_copy(
        update={
            "ollama_model": "local:1b",
            "model_routes": {"support": RouteRule(primary="ollama-chat")},
        }
    )
    with pytest.raises(ValueError, match="primary provider"):
        await provision(config, "invalid", False, allow_alias=("support",))
    token = await provision(config, "test", False, allow_alias=("support",), allow_ollama=True)
    identity = await Authenticator(resources.sessions).authenticate(token)
    try:
        assert identity.allowed_models == {"fake-chat", "ollama-chat", "support"}
    finally:
        async with resources.sessions.begin() as session:
            await session.execute(delete(Tenant).where(Tenant.id == identity.tenant_id))


@pytest.fixture
def traces(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    sink = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(sink))
    monkeypatch.setattr("app.core.lifespan.tracing.configure", lambda settings: provider)
    return sink


async def test_routing_outage_and_cache(
    traces: InMemorySpanExporter,
    migrated: Settings,
    resources: Resources,
    approved: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first, _, other = approved
    caplog.set_level(logging.INFO)
    config = migrated.model_copy(
        update={
            "ollama_model": "local:1b",
            "breaker_threshold": 1,
            "model_routes": {
                "support": RouteRule(
                    primary="fake-chat", fallbacks=("ollama-chat",), max_tokens=256
                )
            },
        }
    )
    attempts = 0

    async def upstream(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert request.url.path == "/api/chat" and "authorization" not in request.headers
        assert request.headers["traceparent"].split("-")[1] == "e" * 32
        assert "baggage" not in request.headers and "tracestate" not in request.headers
        return httpx.Response(
            200,
            json={
                "model": "local:1b",
                "message": {"role": "assistant", "content": "backup"},
                "done": True,
                "done_reason": "stop",
                "eval_count": 2,
                "prompt_eval_count": 5,
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", upstream)
    async with resources.sessions.begin() as session:
        for account, extra in [(first, ["ollama-chat"]), (other, [])]:
            await session.execute(
                update(TenantPolicy)
                .where(TenantPolicy.tenant_id == account.identity.tenant_id)
                .values(allowed_models=["fake-chat", "support", *extra])
            )
    warm = COLD | {"model": "support"}
    cold = warm | {"max_tokens": 64}
    headers = (
        first.headers
        | EXACT
        | {
            "traceparent": f"00-{'e' * 32}-1234567890123456-01",
            "baggage": "demo=private-baggage",
            "tracestate": "demo=private-state",
        }
    )
    try:
        async with replica(config) as (app, client):
            service: Gateway = app.state.gateway
            main = service.providers["fake-chat"]
            local = service.providers["ollama-chat"]
            assert isinstance(main, FakeProvider) and isinstance(local, OllamaProvider)
            aliases = (await client.get("/v1/models", headers=other.headers)).json()["data"]
            assert [m["id"] for m in aliases] == ["fake-chat", "support"]
            invalid: list[tuple[dict[str, object], int]] = [
                ({"max_tokens": 257}, 400),
                ({"model": "unknown"}, 403),
                ({"model": "ollama-chat"}, 403),
            ]
            for update_body, status in invalid:
                assert (
                    await client.post(PATH, headers=other.headers, json=warm | update_body)
                ).status_code == status
            assert main.calls == attempts == 0
            assert (await client.post(PATH, headers=headers, json=warm)).headers[
                "x-cache-status"
            ] == "MISS"
            main.failure = "connect"
            for _ in range(2):
                fallback = await client.post(PATH, headers=headers, json=cold)
                assert fallback.status_code == 200
                assert fallback.headers["x-cache-status"] == "MISS"
                assert fallback.headers["x-provider"] == "ollama"
                assert fallback.headers["x-model-alias"] == "support"
                assert fallback.json()["model"] == "local:1b"
                assert fallback.json()["usage"]["total_tokens"] == 7
            denied = await client.post(PATH, headers=other.headers, json=cold)
            assert (
                denied.status_code == 503
                and denied.json()["error"]["code"] == "provider_unavailable"
            )
            cached = await client.post(PATH, headers=headers, json=warm)
            assert cached.headers["x-cache-status"] == "EXACT_HIT"
            assert cached.headers["x-provider"] == "fake"
            assert main.calls == attempts == 2
            page = await history(app, client, first)
            assert page["generation"]["fallback_attempts"] == 2
            assert page["generation"]["statuses"] == {"success": 3, "connect": 1}
            assert page["generation"]["tokens_in"] is None
            assert page["requests"][0]["attempts"] == []
            assert page["requests"][1]["attempts"][0]["provider"] == "ollama"
            metrics = (await client.get("/metrics")).text
            assert 'cacherelay_cache_events_total{event="fallback_skipped"} 2.0' in metrics
            assert (
                'cacherelay_failovers_total{model="local:1b",'
                'outcome="success",provider="ollama"} 2.0' in metrics
            )
            assert 'category="connect"' in metrics and 'state="open"' in metrics
            assert '"actual_model": "local:1b"' in caplog.text
            assert first.token not in caplog.text + metrics
            assert "same prompt" not in caplog.text + metrics
        assert local.client.is_closed
        spans = traces.get_finished_spans()
        backups = [
            s
            for s in spans
            if s.name == "provider.attempt" and s.attributes and s.attributes["fallback"]
        ]
        assert len(backups) == 2
        assert all(s.context and s.context.trace_id == int("e" * 32, 16) for s in backups)
        serialized = "".join(s.to_json() for s in spans)
        for marker in ("private-baggage", "private-state", first.token, "same prompt", "backup"):
            assert marker not in serialized
    finally:
        await resources.redis.delete(epoch_keys(first.identity.tenant_id, "support")[1])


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


@pytest.mark.parametrize("alias", ["ollama-chat", "openai-chat"])
async def test_contradictory_success_never_publishes(
    migrated: Settings,
    approved: tuple[Account, Account, Account],
    resources: Resources,
    monkeypatch: pytest.MonkeyPatch,
    alias: str,
) -> None:
    account = approved[0]
    config = migrated.model_copy(
        update={
            "cacherelay_openai_api_key": SecretStr("test-upstream-credential"),
            "ollama_model": "test",
            "openai_model": "test",
            "model_routes": {alias: RouteRule(primary=alias, fallbacks=("fake-chat",))},
        }
    )
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == account.identity.tenant_id)
            .values(allowed_models=[alias, "fake-chat"], semantic_workload=WORKLOAD)
        )
    attempts = 0

    async def upstream(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        message: dict[str, object] = {"role": "assistant", "content": "answer"}
        raw: dict[str, object] = {"model": "test", "error": None}
        if attempts == 1:
            raw["error"] = {"message": "private"}
        elif attempts == 2:
            message["tool_calls"] = [{"function": {"name": "private", "arguments": {}}}]
        if alias == "ollama-chat":
            raw.update(done=True, done_reason="stop", message=message)
        else:
            raw.update(choices=[{"index": 0, "message": message, "finish_reason": "stop"}])
        return httpx.Response(200, json=raw)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", upstream)
    model = AsyncMock(version=VERSION)
    model.embed.return_value = VECTOR.pack(1, *([0.0] * (DIM - 1)))
    index = "test" + account.identity.tenant_id.hex
    body = ChatRequest.model_validate(
        {
            "model": alias,
            "temperature": 0,
            "messages": [{"role": "user", "content": "How do I export a report?"}],
        }
    )
    headers = account.headers | {"X-Cache-Mode": "semantic"}
    async with replica(config) as (app, client):
        gateway: Gateway = app.state.gateway
        cache = gateway.flight.cache
        semantic = SemanticCache(cache, model, 1, index, index + ":")
        await semantic.initialize()
        gateway.flight.semantic = semantic
        try:
            identity = await gateway.auth.authenticate(account.token)
            epochs = await cache.snapshot(identity.tenant_id, alias, time.perf_counter() + 2)
            key = cache_key(
                identity, body, gateway.providers[alias], config.cache_route_version, epochs
            )
            document = semantic.prefix + key.fingerprint
            for expected in (1, 2):
                failed = await client.post(PATH, headers=headers, json=body.model_dump())
                assert failed.status_code == 503 and "private" not in failed.text
                assert attempts == expected and calls(app) == 0
                assert not await resources.redis.exists(key.entry, key.lease, document)
            for status in ("MISS", "EXACT_HIT"):
                result = await client.post(PATH, headers=headers, json=body.model_dump())
                assert result.status_code == 200 and result.headers["x-cache-status"] == status
            assert attempts == 3 and calls(app) == 0
            assert await resources.redis.exists(key.entry, document) == 2
        finally:
            await resources.redis.ft(index).dropindex(delete_documents=True)
            await resources.redis.delete(epoch_keys(account.identity.tenant_id, alias)[1])


def cache_diagnostics(service: Gateway) -> dict[str, float]:
    return {
        f"{sample.name}{sample.labels}": sample.value
        for metric in (
            service.metrics.cache_errors,
            service.metrics.cache_events,
            service.metrics.cache_duration,
        )
        for family in metric.collect()
        for sample in family.samples
        if sample.name.endswith(("_total", "_count", "_sum"))
    }


async def test_faq_policy_and_reuse(
    traces: InMemorySpanExporter,
    migrated: Settings,
    approved: tuple[Account, Account, Account],
    resources: Resources,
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
            assert seed.headers["x-cache-status"] == "MISS", cache_diagnostics(service)
            assert (
                service.metrics.registry.get_sample_value(
                    "cacherelay_cache_events_total", {"event": "semantic_stored"}
                )
                == 1
            ), cache_diagnostics(service)
            assert (await send(first, a)).headers["x-cache-status"] == "EXACT_HIT"
            hit = await send(first, b)
            assert hit.headers["x-cache-status"] == "SEMANTIC_HIT", cache_diagnostics(service)
            assert hit.json()["choices"] == seed.json()["choices"]
            page = await history(app, client, first)
            assert page["generation"]["count"] == 1
            names = Counter(s.name for s in traces.get_finished_spans())
            assert names["embedding"] == names["semantic.search"] == 2
            assert names["cache.lookup"] >= 3
            assert names["singleflight.acquire"] == names["provider.attempt"] == 1
            assert page["embedding"]["count"] == 2
            assert page["embedding"]["estimated_usd"] is None
            assert [a["kind"] for a in page["requests"][0]["attempts"]] == ["embedding"]
            assert page["requests"][1]["attempts"] == []
            assert hit.json()["id"] != seed.json()["id"] and calls(app) == 1
            assert (await send(first, b, "off")).headers["x-cache-status"] == "BYPASS"
            assert (await send(first, b, "exact")).headers["x-cache-status"] == "MISS"
            assert (await send(first, "unapproved")).headers["x-cache-status"] == "MISS"
            assert model.embed.await_count == 2
            counted = EncodedVector(model.embed.return_value)
            counted.tokens = 7
            model.embed.return_value = counted
            service.settings = service.settings.model_copy(
                update={
                    "usage_prices": {
                        f"embedding/local/{VERSION}": Price(
                            version="demo-embed", input=Decimal("0.25"), output=Decimal(0)
                        )
                    }
                }
            )
            assert (await send(second, b)).headers["x-cache-status"] == "MISS"
            assert (await send(other, b)).headers["x-cache-status"] == "MISS"
            # A different paraphrase must still hit while generation is blocked.
            breaker = service.router.breakers[("fake", "fake-v1")]
            for _ in range(migrated.breaker_threshold):
                ticket = breaker.enter()
                assert ticket is not None
                breaker.finish(ticket, False)
            before = calls(app)
            assert (await send(first, b, "off")).status_code == 503
            blocked = await send(second, a)
            assert blocked.headers["x-cache-status"] == "SEMANTIC_HIT", cache_diagnostics(service)
            priced = await history(app, client, first)
            assert priced["embedding"]["unknown_costs"] == 2
            assert Decimal(priced["embedding"]["known_estimated_usd"]) == Decimal("0.00000350")
            assert priced["embedding"]["estimated_usd"] is None
            (only,) = priced["requests"][0]["attempts"]
            assert only["kind"] == "embedding" and only["price_version"] == "demo-embed"
            assert only["tokens_in"] == 7 and only["tokens_out"] == 0
            assert calls(app) == before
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
        await asyncio.gather(
            a.state.gateway.writer.queue.join(), b.state.gateway.writer.queue.join()
        )
        page = await history(a, left, approved[0])
        assert page["request_count"] == 100
        assert page["generation"]["count"] == 1
        assert page["cache_outcomes"] == dict(outcomes)
        assert all(not r["attempts"] for r in page["requests"] if r["cache_outcome"] != "MISS")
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
    # A closed port can time out or fail immediately depending on the OS.
    # Exercise both paths with the real Redis client and controlled TCP peers.
    silent = True

    async def unavailable_peer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            if silent:
                await reader.read()
        finally:
            writer.close()

    server = await asyncio.start_server(unavailable_peer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    unavailable = migrated.model_copy(
        update={"redis_url": SecretStr(f"redis://127.0.0.1:{port}/0")}
    )
    async with server, replica(migrated) as (app, client), create_redis(unavailable) as down:
        gateway: Gateway = app.state.gateway
        cache = gateway.flight.cache
        first = await client.post(PATH, headers=headers, json=COLD)
        assert first.headers["x-cache-status"] == "MISS"
        healthy = cache.redis
        cache.redis = down
        uncertain = await client.post(PATH, headers=headers, json=COLD)
        assert uncertain.status_code == 503
        assert uncertain.json()["error"]["code"] == "coordination_busy"
        assert calls(app) == 1
        silent = False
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
            page = await history(app, client, approved[0])
            assert page["statuses"] == {"499": 1}
            assert page["generation"]["statuses"] == {"cancelled": 1}
        assert (await client.post(PATH, headers=headers, json=COLD)).headers[
            "x-cache-status"
        ] == "MISS"
        assert calls(app) == 1


@pytest.mark.parametrize("loss", ["replacement", "invalidation", "read_failure", "none"])
async def test_retry_rechecks_leader(
    migrated: Settings,
    approved: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
    loss: str,
) -> None:
    async with replica(migrated) as (app, client):
        gateway: Gateway = app.state.gateway
        cache = gateway.flight.cache
        provider = gateway.providers["fake-chat"]
        acquire = cache.acquire
        leases: list[CacheKey] = []
        attempts = 0

        async def capture(key: CacheKey, token: str, deadline: float) -> bool:
            leases.append(key)
            return await acquire(key, token, deadline)

        async def reject(body: ChatRequest) -> Generation:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                if loss == "replacement":
                    await cache.redis.set(leases[0].lease, "successor", px=5000)
                elif loss == "invalidation":
                    await cache.redis.set(leases[0].epochs[1], "0" * 32)
                elif loss == "read_failure":
                    monkeypatch.setattr(
                        cache, "lookup", AsyncMock(side_effect=CoordinationTimeout("lookup"))
                    )
            elif loss == "none":
                return await FakeProvider().complete(body)
            raise ProviderUnavailable(Failure.CONNECT)

        monkeypatch.setattr(cache, "acquire", capture)
        monkeypatch.setattr(provider, "complete", reject)
        response = await client.post(PATH, headers=approved[0].headers | EXACT, json=COLD)
        assert len(leases) == 1
        key = leases[0]
        if loss == "none":
            assert response.status_code == 200 and response.headers["x-cache-status"] == "MISS"
            hit = await client.post(PATH, headers=approved[0].headers | EXACT, json=COLD)
            assert hit.status_code == 200 and hit.headers["x-cache-status"] == "EXACT_HIT"
            assert attempts == 2 and not await cache.redis.exists(key.lease)
            return
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "coordination_busy"
        if loss == "replacement":
            assert await cache.redis.get(key.lease) == b"successor"
            await cache.redis.delete(key.lease)
        assert not await cache.redis.exists(key.entry, key.lease)
        assert attempts == 1


@pytest.mark.parametrize("mode", ["off", "exact"])
async def test_http_disconnect_cancels_leader(
    migrated: Settings,
    approved: tuple[Account, Account, Account],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    started, cancelled, released = asyncio.Event(), asyncio.Event(), asyncio.Event()
    headers = approved[0].headers | {"X-Cache-Mode": mode}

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
                    if mode == "exact":
                        await released.wait()
            finally:
                server.should_exit = True
                await serving

        assert not gateway.flight._pollers
        metrics = (await local.get("/metrics")).text
        assert "cacherelay_inflight 0.0" in metrics
        expected = "MISS" if mode == "exact" else "BYPASS"
        assert (
            f'cacherelay_requests_total{{cache="{expected}",route="chat",status="499"}} 1.0'
            in metrics
        )
        assert (await local.post(PATH, headers=headers, json=COLD)).headers[
            "x-cache-status"
        ] == expected
        assert calls(app) == 1


async def history(app: FastAPI, client: AsyncClient, admin: Account) -> dict[str, Any]:
    await app.state.gateway.writer.queue.join()
    result = await client.get("/v1/usage?limit=100", headers=admin.headers)
    assert result.status_code == 200, result.text
    return dict(result.json())


async def test_usage_api(migrated: Settings, approved: tuple[Account, Account, Account]) -> None:
    first, member, other = approved
    config = migrated.model_copy(
        update={
            "usage_prices": {
                "generation/fake/fake-v1": Price(
                    version="demo", input=Decimal("2.5"), output=Decimal("5")
                )
            }
        }
    )
    async with replica(config) as (app, client):
        foreign = await client.post(PATH, headers=other.headers, json=BODY)
        mine = await client.post(PATH, headers=first.headers, json=BODY)
        assert foreign.status_code == mine.status_code == 200
        assert (await client.get("/v1/usage")).status_code == 401
        assert (await client.get("/v1/usage", headers=member.headers)).status_code == 403
        for bad in (
            "tenant_id=foreign",
            "limit=101",
            "limit=2&limit=1",
            "cursor=bad",
            "start=2020-01-01T00:00:00Z",
            "start=bad",
        ):
            assert (await client.get("/v1/usage?" + bad, headers=first.headers)).status_code == 400
        page = await history(app, client, first)
        assert page["request_count"] == 4
        assert page["statuses"] == {"200": 1, "403": 1, "400": 2}
        assert page["cache_outcomes"] == {"BYPASS": 1}
        entry = page["requests"][-1]
        assert UUID(entry["request_id"]).hex == mine.headers["x-request-id"]
        assert entry["attempts"][0]["price_version"] == "demo"
        assert Decimal(page["generation"]["estimated_usd"]) == Decimal("0.000010")
        assert "same prompt" not in str(page) and first.token not in str(page)
        params = {"limit": "2", "start": page["start"], "end": page["end"]}
        one = (await client.get("/v1/usage", params=params, headers=first.headers)).json()
        two = (
            await client.get(
                "/v1/usage", params=params | {"cursor": one["next_cursor"]}, headers=first.headers
            )
        ).json()
        assert two["next_cursor"] is None
        assert one["requests"] + two["requests"] == page["requests"]


async def test_usage_retry(
    traces: InMemorySpanExporter, migrated: Settings, approved: tuple[Account, Account, Account]
) -> None:
    admin = approved[0]
    async with replica(migrated.model_copy(update={"fake_failure": "connect"})) as (app, client):
        assert (await client.post(PATH, headers=admin.headers, json=BODY)).status_code == 503
        page = await history(app, client, admin)
        spans = traces.get_finished_spans()
        assert sum(s.name == "provider.backoff" for s in spans) == 1
        assert [
            s.attributes["retry"] for s in spans if s.name == "provider.attempt" and s.attributes
        ] == [False, True]
        assert page["generation"]["retries"] == 1
        assert page["generation"]["unknown_costs"] == 2
        assert page["generation"]["estimated_usd"] is None
        assert [a["retry"] for a in page["requests"][0]["attempts"]] == [False, True]


async def test_atomic_duplicate(
    resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    identity = accounts[0].identity
    event = Event(uuid4(), "chat", tenant_id=identity.tenant_id, key_id=identity.key_id, status=200)
    recorder = Recorder(event, {}, Metrics())
    recorder.attempt(
        "generation", "fake", "fake-v1", "success", datetime.now(UTC), time.perf_counter()
    )
    repository = Repository(resources.sessions)
    await asyncio.gather(repository.persist(event), repository.persist(event))
    async with resources.sessions() as session:
        assert await session.get(UsageRequest, event.request_id)
        attempt = (
            await session.scalars(select(UsageAttempt).filter_by(request_id=event.request_id))
        ).one()
        assert (
            attempt.tokens_in is None
            and attempt.billing == "unknown"
            and attempt.estimated_usd is None
        )


async def test_accounting_database_failure_after_auth(
    migrated: Settings, approved: tuple[Account, Account, Account]
) -> None:
    unavailable = migrated.model_copy(
        update={
            "database_url": SecretStr("postgresql+asyncpg://127.0.0.1:1/test"),
            "db_pool_timeout_seconds": 0.15,
        }
    )
    engine = create_engine(unavailable)
    admin = approved[0]
    try:
        async with replica(migrated) as (app, client):
            service: Gateway = app.state.gateway
            writer = service.writer
            assert writer
            persist = writer.persist
            writer.persist = Repository(async_sessionmaker(engine)).persist
            result = await client.post(PATH, headers=admin.headers, json=BODY)
            assert result.status_code == 200
            await writer.queue.join()
            sample = service.metrics.registry.get_sample_value
            assert sample("cacherelay_accounting_failures_total") == 3
            assert sample("cacherelay_accounting_dropped_total", {"reason": "exhausted"}) == 1
            writer.persist = persist
            recovered = await client.post(PATH, headers=admin.headers, json=BODY)
            assert recovered.status_code == 200
            page = await history(app, client, admin)
            assert page["request_count"] == 1
            assert UUID(page["requests"][0]["request_id"]).hex == recovered.headers["x-request-id"]
    finally:
        await engine.dispose()


async def test_accounting_key_must_belong_to_tenant(
    resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    from sqlalchemy.exc import IntegrityError

    owner, _, other = accounts
    event = Event(
        uuid4(),
        "chat",
        tenant_id=owner.identity.tenant_id,
        key_id=other.identity.key_id,
        status=200,
    )
    repo = Repository(resources.sessions)
    with pytest.raises(IntegrityError):
        await repo.persist(event)
    event.key_id = owner.identity.key_id
    await repo.persist(event)
    async with resources.sessions.begin() as session:
        await session.execute(delete(ApiKey).where(ApiKey.id == event.key_id))
    async with resources.sessions() as session:
        row = await session.get(UsageRequest, event.request_id)
        assert row and row.key_id is None and row.tenant_id == event.tenant_id


async def test_history_single_snapshot(
    resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    from datetime import timedelta

    from sqlalchemy import event as sql_events

    owner = accounts[0].identity
    event = Event(uuid4(), "chat", tenant_id=owner.tenant_id, key_id=owner.key_id, status=200)
    recorder = Recorder(event, {}, Metrics())
    for _ in range(2):
        recorder.attempt(
            "generation", "fake", "fake-v1", "connect", datetime.now(UTC), time.perf_counter()
        )
    repo = Repository(resources.sessions)
    await repo.persist(event)
    statements: list[str] = []

    def observe(conn: object, cursor: object, statement: str, *args: object) -> None:
        if "usage_" in statement:
            statements.append(statement)

    sql_events.listen(resources.engine.sync_engine, "before_cursor_execute", observe)
    try:
        rows = await repo.page(
            owner.tenant_id, event.created_at, event.created_at + timedelta(seconds=1), 1, None
        )
        assert len(rows) == 1 and len(rows[0].attempts) == 2
        assert len(statements) == 1
    finally:
        sql_events.remove(resources.engine.sync_engine, "before_cursor_execute", observe)


async def test_semantic_disabled_only_after_exact_miss(
    migrated: Settings, approved: tuple[Account, Account, Account], resources: Resources
) -> None:
    account = approved[0]
    async with resources.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == account.identity.tenant_id)
            .values(semantic_workload=WORKLOAD)
        )
    async with replica(migrated) as (app, client):
        for expected in ("MISS", "EXACT_HIT"):
            response = await client.post(
                PATH, headers=account.headers | {"X-Cache-Mode": "semantic"}, json=COLD
            )
            assert response.headers["x-cache-status"] == expected
        assert (
            app.state.gateway.metrics.registry.get_sample_value(
                "cacherelay_semantic_total", {"reason": "disabled"}
            )
            == 1
        )


async def test_blocked_writer_cannot_exhaust_auth_pool(
    migrated: Settings, approved: tuple[Account, Account, Account], resources: Resources
) -> None:
    from sqlalchemy import text

    config = migrated.model_copy(
        update={"db_pool_size": 1, "db_max_overflow": 0, "db_pool_timeout_seconds": 0.15}
    )
    account = approved[0]
    async with replica(config) as (app, client):
        service: Gateway = app.state.gateway
        assert service.writer
        # Hold only this test key's row. FK insertion waits for the lock,
        # while a plain auth SELECT can still read the committed identity.
        async with resources.sessions.begin() as session:
            await session.execute(
                select(ApiKey).filter_by(id=account.identity.key_id).with_for_update()
            )
            first = await client.post(PATH, headers=account.headers, json=BODY)
            assert first.status_code == 200
            async with asyncio.timeout(2):
                while not await session.scalar(
                    text(
                        "SELECT EXISTS (SELECT FROM pg_stat_activity "
                        "WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid)) "
                        "AND query LIKE 'INSERT INTO usage_requests%')"
                    )
                ):
                    await session.execute(text("SELECT pg_stat_clear_snapshot()"))
                    await asyncio.sleep(0.01)
            second = await client.post(PATH, headers=account.headers, json=BODY)
            assert second.status_code == 200, second.text
        page = await history(app, client, account)
        assert page["generation"]["count"] == 2


async def test_replay_after_lost_commit_reply_and_rollback(
    resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.usage.store import Writer

    identity = accounts[0].identity
    repo = Repository(resources.sessions)
    event = Event(uuid4(), "chat", tenant_id=identity.tenant_id, key_id=identity.key_id, status=200)
    price = Price(version="example", input=Decimal("1.25"), output=Decimal("2.5"))
    recorder = Recorder(event, {"generation/fake/v1": price}, Metrics())
    recorder.attempt(
        "generation", "fake", "v1", "success", datetime.now(UTC), time.perf_counter(), 4, 1
    )
    calls = 0

    async def save(bundle: Event) -> None:
        nonlocal calls
        calls += 1
        await repo.persist(bundle)
        if calls == 1:
            raise ConnectionError("commit acknowledgement lost")

    writer = Writer(save, recorder.metrics, 1)
    writer.submit(event)
    await writer.close()
    assert calls == 2
    # A duplicate child under a new request must roll back its entire parent.
    invalid = replace(event, request_id=uuid4())
    with pytest.raises(IntegrityError):
        await repo.persist(invalid)
    async with resources.sessions() as session:
        assert await session.get(UsageRequest, invalid.request_id) is None
        result = (
            await session.scalars(select(UsageAttempt).filter_by(request_id=event.request_id))
        ).one()
        assert result.estimated_usd == Decimal("0.0000075") and result.billing == "estimated"


async def test_admin_history_rechecks_grants_and_foreign_cursor(
    migrated: Settings, approved: tuple[Account, Account, Account], resources: Resources
) -> None:
    admin, member, foreign = approved
    async with replica(migrated) as (app, client):
        for account in (member, foreign):
            assert (await client.post(PATH, headers=account.headers, json=BODY)).status_code == 200
        await app.state.gateway.writer.queue.join()
        async with resources.sessions() as session:
            other = (
                await session.scalars(
                    select(UsageRequest).filter_by(tenant_id=foreign.identity.tenant_id)
                )
            ).one()
        cursor = f"{other.created_at.isoformat()}/{other.request_id}"
        result = await client.get("/v1/usage", params={"cursor": cursor}, headers=admin.headers)
        assert result.status_code == 200 and result.json()["request_count"] == 1
        assert str(other.request_id) not in result.text
        async with resources.sessions.begin() as session:
            await session.execute(
                update(ApiKey).where(ApiKey.id == admin.identity.key_id).values(role="member")
            )
        assert (await client.get("/v1/usage", headers=admin.headers)).status_code == 403
        async with resources.sessions.begin() as session:
            await session.execute(
                update(ApiKey).where(ApiKey.id == admin.identity.key_id).values(status="revoked")
            )
        assert (await client.get("/v1/usage", headers=admin.headers)).status_code == 401


async def test_batch_replay_and_poison_isolation(
    resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    from app.usage.store import Writer

    repo = Repository(resources.sessions)
    metrics = Metrics()
    actor, _, other = accounts

    def make_event(account: Account) -> Event:
        event = Event(
            uuid4(),
            "chat",
            tenant_id=account.identity.tenant_id,
            key_id=account.identity.key_id,
            status=200,
        )
        Recorder(event, {}, metrics).attempt(
            "generation", "fake", "fake-v1", "success", datetime.now(UTC), time.perf_counter(), 1, 1
        )
        return event

    a, b, c = make_event(actor), make_event(other), make_event(actor)
    await repo.persist_batch([a, b, a])
    await repo.persist_batch([b, a])
    bad = replace(make_event(actor), key_id=other.identity.key_id)
    writer = Writer(repo.persist, metrics, 32, persist_batch=repo.persist_batch)
    for event in (a, bad, c):
        writer.submit(event)
    await writer.close()
    assert (
        metrics.registry.get_sample_value(
            "cacherelay_accounting_dropped_total", {"reason": "exhausted"}
        )
        == 1
    )
    async with resources.sessions() as session:
        assert await session.get(UsageRequest, bad.request_id) is None
        for event in (a, b, c):
            attempt = (
                await session.scalars(select(UsageAttempt).filter_by(request_id=event.request_id))
            ).one()
            assert attempt.attempt_id == event.attempts[0].attempt_id


async def test_delete_key_before_usage_commit(
    migrated: Settings, resources: Resources, accounts: tuple[Account, Account, Account]
) -> None:
    actor = accounts[0]
    entered, release = asyncio.Event(), asyncio.Event()
    async with replica(migrated) as (app, client):
        service: Gateway = app.state.gateway
        writer = service.writer
        assert writer
        persist = writer.persist

        async def delay(event: Event) -> None:
            entered.set()
            await release.wait()
            await persist(event)

        writer.persist = delay
        async with asyncio.timeout(5):
            response = await client.post(PATH, headers=actor.headers, json=BODY)
            assert response.status_code == 200
            rid = UUID(response.headers["x-request-id"])
            await entered.wait()
            async with resources.sessions.begin() as session:
                await session.execute(delete(ApiKey).where(ApiKey.id == actor.identity.key_id))
            release.set()
            await writer.queue.join()
        assert (await client.post(PATH, headers=actor.headers, json=BODY)).status_code == 401
        async with resources.sessions() as session:
            row = await session.get(UsageRequest, rid)
            assert row and row.tenant_id == actor.identity.tenant_id and row.key_id is None
            assert (
                await session.scalars(select(UsageAttempt).filter_by(request_id=rid))
            ).one().tokens_out == 1
        assert (
            service.metrics.registry.get_sample_value("cacherelay_accounting_persisted_total") == 1
        )
