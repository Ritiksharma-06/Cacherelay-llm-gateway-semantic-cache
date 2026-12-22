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


async def test_trace_propagation_and_privacy(
    client: AsyncClient, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from app.tracing import headers
    from app.usage.store import Writer

    provider = TracerProvider()
    sink = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    gateway.tracer = provider.get_tracer("test")
    gateway.writer = Writer(AsyncMock(), gateway.metrics, 2)
    fake = gateway.providers["fake-chat"]
    original = fake.complete
    propagated: dict[str, str] = {}

    async def complete(body: ChatRequest) -> Generation:
        propagated.update(headers())
        return await original(body)

    monkeypatch.setattr(fake, "complete", complete)
    trace_id = "1" * 32
    response = await client.post(
        PATH,
        json=BODY,
        headers={"traceparent": f"00-{trace_id}-1234567890123456-01", "baggage": TOKEN},
    )
    await gateway.writer.close()
    provider.shutdown()
    assert response.status_code == 200
    assert trace_id in propagated["traceparent"] and "baggage" not in propagated
    spans = sink.get_finished_spans()
    assert {s.name for s in spans} >= {
        "gateway.request",
        "auth.authenticate",
        "admission",
        "provider.route",
        "provider.attempt",
        "usage.persist",
    }
    assert all(s.context and s.context.trace_id == int(trace_id, 16) for s in spans)
    root = next(s for s in spans if s.name == "gateway.request")
    write = next(s for s in spans if s.name == "usage.persist")
    assert root.parent and root.parent.span_id == int("1234567890123456", 16)
    assert write.parent and root.context and write.parent.span_id == root.context.span_id
    text = "".join(s.to_json() for s in spans)
    assert response.headers["x-request-id"] in text
    for sensitive in (TOKEN, PROMPT, response.json()["choices"][0]["message"]["content"]):
        assert sensitive not in text


async def test_broken_telemetry(
    client: AsyncClient, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from prometheus_client import Counter, Histogram

    failure = Mock(side_effect=RuntimeError("private contents"))
    gateway.tracer = Mock(start_span=failure)
    monkeypatch.setattr(Counter, "inc", failure)
    monkeypatch.setattr(Histogram, "observe", failure)
    monkeypatch.setattr("app.api.gateway.generate_latest", failure)
    assert (await client.post(PATH, json=BODY)).status_code == 200
    assert (await client.get("/metrics")).status_code == 503


async def test_untrusted_alias_cardinality(client: AsyncClient, gateway: Gateway) -> None:
    for i in range(20):
        body = BODY | {"model": f"private-model-{i}"}
        assert (await client.post(PATH, json=body)).status_code == 403
    metrics = (await client.get("/metrics")).text
    assert "private-model" not in metrics
    requests = [
        line for line in metrics.splitlines() if line.startswith("cacherelay_requests_total{")
    ]
    assert len(requests) == 1 and requests[0].endswith(" 20.0")


@pytest.mark.parametrize("reply", [b"200 OK", b"400 private-collector-marker"])
async def test_otlp_batches_to_loopback(
    client: AsyncClient, gateway: Gateway, reply: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    from app import tracing

    received: asyncio.Queue[bytes] = asyncio.Queue(4)

    async def collect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(3):
                lines = (await reader.readuntil(b"\r\n\r\n")).lower().splitlines()
                assert lines[0].startswith(b"post /v1/traces ")
                size = int(
                    next(line for line in lines if line.startswith(b"content-length:")).split(b":")[
                        1
                    ]
                )
                received.put_nowait(await reader.readexactly(size))
                writer.write(
                    b"HTTP/1.1 " + reply + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(collect, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        endpoint = f"http://127.0.0.1:{port}/v1/traces"
        provider = tracing.configure(
            gateway.settings.model_copy(
                update={"trace_endpoint": endpoint, "trace_sample_ratio": 1.0}
            )
        )
        assert provider
        gateway.tracer = provider.get_tracer("test")
        try:
            response = await client.post(PATH, json=BODY)
            assert response.status_code == 200
            async with asyncio.timeout(4):
                data = await received.get()
            assert b"provider.attempt" in data and b"gateway.request" in data
            assert TOKEN.encode() not in data and PROMPT.encode() not in data
        finally:
            await tracing.shutdown(provider)
        assert "private-collector-marker" not in caplog.text


async def test_accounting_capture_failure_keeps_provider_success(
    client: AsyncClient, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.usage.events import Recorder
    from app.usage.store import Writer

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("private")

    persist = AsyncMock()
    gateway.writer = Writer(persist, gateway.metrics, 1)
    monkeypatch.setattr(Recorder, "attempt", fail)
    try:
        assert (await client.post(PATH, json=BODY)).status_code == 200
        assert (
            gateway.metrics.registry.get_sample_value(
                "cacherelay_accounting_dropped_total", {"reason": "capture"}
            )
            == 1
        )
        persist.assert_not_awaited()
        assert (
            gateway.metrics.registry.get_sample_value("cacherelay_successful_chat_attempts_total")
            == 1
        )
    finally:
        await gateway.writer.close()


async def test_span_context_failure_isolated(
    client: AsyncClient, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider()
    gateway.tracer = provider.get_tracer("test")
    monkeypatch.setattr("app.tracing.trace.use_span", Mock(side_effect=RuntimeError("private")))
    try:
        assert (await client.post(PATH, json=BODY)).status_code == 200
    finally:
        provider.shutdown()


async def test_remote_parent_cannot_force_sampling(
    gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import tracing

    endpoint = "http://127.0.0.1:1/v1/traces"
    provider = tracing.configure(
        gateway.settings.model_copy(update={"trace_endpoint": endpoint, "trace_sample_ratio": 0.5})
    )
    assert provider
    try:
        # This caller-controlled ID always passed the old ratio test.
        monkeypatch.setattr("app.tracing.secrets.randbits", lambda bits: (1 << bits) - 1)
        remote = "00-00000000000000000000000000000001-abcdef1234567890-01"
        with tracing.request_span(provider.get_tracer("test"), "id", "chat", remote) as root:
            assert root and not root.is_recording()
            with tracing.span("provider.attempt") as attempt:
                assert attempt and not attempt.is_recording()
                assert tracing.headers()["traceparent"].endswith("-00")
    finally:
        await tracing.shutdown(provider)
