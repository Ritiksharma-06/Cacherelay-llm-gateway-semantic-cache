import asyncio
import logging
import time
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.api.gateway import MAX_BODY_BYTES
from app.api.schemas import ChatRequest
from app.core.config import Settings
from app.db.identity import Identity
from app.gateway.service import Gateway
from app.main import create_app
from app.providers.base import Generation
from app.providers.fake import FakeProvider
from app.telemetry import Metrics

pytestmark = pytest.mark.asyncio
PATH = "/v1/chat/completions"
PROMPT = "private-prompt-marker"
TOKEN = "private-credential-marker"
BODY = {"model": "fake-chat", "messages": [{"role": "user", "content": PROMPT}]}


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def gateway(fake: FakeProvider) -> Gateway:
    auth = AsyncMock()
    auth.authenticate.return_value = Identity(
        uuid4(),
        uuid4(),
        "member",
        frozenset({"fake-chat"}),
        1,
        100,
        10,
        50,
        5,
    )
    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://localhost/test"),
        redis_url=SecretStr("redis://localhost"),
        provider_concurrency=1,
        max_inflight_requests=2,
        metrics_token=None,
        cacherelay_openai_api_key=None,
        model_routes={},
        breaker_threshold=5,
    )
    return Gateway(settings, auth, AsyncMock(), {"fake-chat": fake}, Metrics(), AsyncMock())


@pytest_asyncio.fixture
async def client(gateway: Gateway) -> AsyncIterator[AsyncClient]:
    app = create_app()
    app.state.gateway = gateway
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as http:
        yield http


@pytest.mark.parametrize(
    "bad",
    [
        {"stream": True},
        {"stream": 0},
        {"tools": []},
        {"user": "tenant"},
        {"provider_url": "http://example.org"},
        {"model": "../untrusted"},
        {"max_tokens": True},
        {"max_tokens": 0},
        {"max_tokens": 4097},
        {"temperature": "0"},
        {"temperature": 2.1},
        {"top_p": 0},
        {"top_p": 1.1},
        {"messages": []},
        {"messages": [{"role": "tool", "content": PROMPT}]},
        {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]},
        {"messages": [{"role": "user", "content": PROMPT, "name": "test"}]},
        {"messages": [{"role": "user", "content": ""}]},
        {"messages": [{"role": "user", "content": "x" * 16385}]},
        {"messages": [{"role": "user", "content": "x"}] * 65},
    ],
)
async def test_validation(client: AsyncClient, fake: FakeProvider, bad: dict[str, object]) -> None:
    response = await client.post(PATH, json=BODY | bad)
    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert response.headers["x-request-id"]
    assert response.headers["x-cache-status"] == "BYPASS"
    assert PROMPT not in response.text
    assert fake.calls == 0


async def test_contract_and_errors(client: AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()
    responses = spec["paths"][PATH]["post"]["responses"]
    assert "400" in responses and "422" not in responses
    schema = spec["components"]["schemas"]["ChatRequest"]
    assert schema["properties"]["stream"]["const"] is False
    for field, value in [("temperature", -1), ("stream", True), ("max_tokens", 0)]:
        response = await client.post(PATH, json=BODY | {field: value})
        assert response.status_code == 400
        assert field in response.json()["error"]["message"]


async def test_metrics_are_private_by_default(gateway: Gateway) -> None:
    app = create_app()
    app.state.gateway = gateway
    transport = ASGITransport(app=app, client=("192.0.2.10", 10000))
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        assert (await http.get("/metrics")).status_code == 403


@pytest.mark.parametrize(
    "duplicate",
    [
        '{"stream":true,"stream":false,"model":"fake-chat",'
        '"messages":[{"role":"user","content":"x"}]}',
        '{"model":"fake-chat","messages":[{"role":"tool","role":"user","content":"x"}]}',
    ],
)
async def test_duplicate_json_keys(client: AsyncClient, fake: FakeProvider, duplicate: str) -> None:
    result = await client.post(
        PATH, headers={"Content-Type": "application/json"}, content=duplicate
    )
    assert result.status_code == 400
    assert result.json()["error"]["code"] == "invalid_request"
    assert fake.calls == 0


async def test_body_and_cache_bounds(client: AsyncClient, fake: FakeProvider) -> None:
    async def oversized() -> AsyncIterator[bytes]:
        yield b" " * MAX_BODY_BYTES
        yield b"{}"

    for content in (b"{", b"\xff", b"x" * (MAX_BODY_BYTES + 1), oversized()):
        result = await client.post(
            PATH, headers={"Content-Type": "application/json"}, content=content
        )
        assert result.status_code == 400
    denied = await client.post(PATH, headers={"X-Cache-Mode": "exact"}, json=BODY)
    assert denied.status_code == 403
    assert (
        await client.post(PATH, headers={"X-Cache-Mode": "semantic"}, json=BODY)
    ).status_code == 403
    for mode in ("custom", "off, exact", "semantic, semantic"):
        assert (
            await client.post(PATH, headers={"X-Cache-Mode": mode}, json=BODY)
        ).status_code == 400
    assert (await client.post(PATH + "?temperature=1", json=BODY)).status_code == 400
    assert fake.calls == 0


@pytest.mark.parametrize(
    ("failure", "status"), [("rejected", 400), ("timeout", 504), ("unavailable", 503)]
)
async def test_provider_failures(
    client: AsyncClient,
    fake: FakeProvider,
    failure: str,
    status: int,
) -> None:
    fake.failure = failure
    result = await client.post(PATH, json=BODY)
    assert result.status_code == status
    assert fake.calls == 1
    assert result.json()["error"]["code"]
    fake.failure = "none"
    assert (await client.post(PATH, json=BODY)).status_code == 200


async def test_deadlines(client: AsyncClient, gateway: Gateway, fake: FakeProvider) -> None:
    async def stalled_body() -> AsyncIterator[bytes]:
        yield b"{"
        await asyncio.Event().wait()

    gateway.settings = gateway.settings.model_copy(update={"request_timeout_seconds": 0.05})
    async with asyncio.timeout(3):
        result = await client.post(PATH, content=stalled_body())
        assert result.status_code == 504
        assert fake.calls == 0
        fake.latency_ms = 10000
        assert (await client.post(PATH, json=BODY)).status_code == 504
        gateway.settings = gateway.settings.model_copy(
            update={"request_timeout_seconds": 2, "provider_timeout_seconds": 0.05}
        )
        assert (await client.post(PATH, json=BODY)).status_code == 504
        assert fake.calls == 2
        assert (
            gateway.metrics.registry.get_sample_value(
                "cacherelay_provider_failures_total",
                {"provider": "fake", "model": "fake-v1", "category": "timeout"},
            )
            == 2
        )
        fake.latency_ms = 0
        assert (await client.post(PATH, json=BODY)).status_code == 200


async def test_enclosing_timer_expiry_counts_as_provider_timeout(
    client: AsyncClient, gateway: Gateway, fake: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate the event loop firing a timer before the performance clock
    # crosses the computed deadline. Cancellation reaches a child task.
    now = time.perf_counter()
    monkeypatch.setattr(time, "perf_counter", lambda: now)
    gateway.settings = gateway.settings.model_copy(update={"request_timeout_seconds": 0.05})
    breaker = gateway.router.breakers[(fake.name, fake.model)]
    fake.latency_ms = 10000
    async with asyncio.timeout(2):
        assert (await client.post(PATH, json=BODY)).status_code == 504
    assert fake.calls == 1 and breaker.failures == 1
    assert (
        gateway.metrics.registry.get_sample_value(
            "cacherelay_provider_failures_total",
            {"provider": "fake", "model": "fake-v1", "category": "timeout"},
        )
        == 1
    )


@pytest.mark.parametrize("stage", ["authentication", "admission", "provider"])
async def test_deadline_when_await_does_not_yield(
    client: AsyncClient,
    gateway: Gateway,
    fake: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    # Advance the clock without giving the asyncio timeout callback a turn.
    now = time.perf_counter()
    monkeypatch.setattr(time, "perf_counter", lambda: now)
    gateway.settings = gateway.settings.model_copy(
        update={"request_timeout_seconds": 10, "provider_timeout_seconds": 2}
    )
    authenticate = gateway.auth.authenticate
    generate = fake.complete
    admitted = False

    async def auth(token: str) -> Identity:
        nonlocal now
        if stage == "authentication":
            now += 11
        return await authenticate(token)

    async def admit(identity: Identity) -> None:
        nonlocal now, admitted
        admitted = True
        if stage == "admission":
            now += 11

    async def complete(body: ChatRequest) -> Generation:
        nonlocal now
        now += 3
        return await generate(body)

    monkeypatch.setattr(gateway.auth, "authenticate", auth)
    monkeypatch.setattr(gateway.limiter, "admit", admit)
    monkeypatch.setattr(fake, "complete", complete)
    result = await client.post(PATH, json=BODY)
    assert result.status_code == 504
    assert admitted == (stage != "authentication")
    assert fake.calls == int(stage == "provider")


async def test_capacity_and_cancellation(
    client: AsyncClient,
    gateway: Gateway,
    fake: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    original = fake.complete

    async def hang(body: ChatRequest) -> Generation:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(fake, "complete", hang)
    async with asyncio.timeout(3):
        task = asyncio.create_task(client.post(PATH, json=BODY))
        await started.wait()
        busy = await client.post(PATH, json=BODY)
        assert busy.status_code == 503
        assert busy.json()["error"]["code"] == "provider_busy"
        async with gateway.requests:
            full = await client.get("/v1/models")
            assert full.status_code == 503
            assert full.json()["error"]["code"] == "gateway_busy"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert gateway.router.breakers[(fake.name, fake.model)].failures == 0
        monkeypatch.setattr(fake, "complete", original)
        assert (await client.post(PATH, json=BODY)).status_code == 200
        assert "cacherelay_inflight 0.0" in (await client.get("/metrics")).text


async def test_redaction_and_metrics(
    client: AsyncClient,
    gateway: Gateway,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.INFO)
    success = await client.post(PATH, json=BODY, headers={"X-Request-ID": PROMPT})
    assert success.headers["x-request-id"] in caplog.text
    assert success.headers["x-request-id"] != PROMPT
    monkeypatch.setattr(gateway.auth, "authenticate", AsyncMock(side_effect=RuntimeError(TOKEN)))
    failure = await client.post(PATH, json=BODY)
    assert failure.status_code == 500
    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert 'cacherelay_provider_calls_total{provider="fake"} 1.0' in metrics.text
    assert "cacherelay_request_duration_seconds_bucket" in metrics.text
    for leak in [TOKEN, PROMPT]:
        assert leak not in failure.text + caplog.text + metrics.text
    gateway.settings = gateway.settings.model_copy(update={"metrics_token": SecretStr("private")})
    assert (await client.get("/metrics")).status_code == 403
    assert (
        await client.get("/metrics", headers={"Authorization": "Bearer private"})
    ).status_code == 200
