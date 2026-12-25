import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import SecretStr

from app.api.schemas import ChatRequest, Message
from app.core.config import Settings
from app.core.deadline import deadline_timeout
from app.core.errors import GatewayError
from app.providers.base import Failure, ProviderRejected, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.providers.http import retry_after
from app.providers.ollama import OllamaProvider
from app.providers.openai import MAX_RESPONSE_BYTES, OpenAIProvider
from app.routing.router import Router
from app.telemetry import Metrics

pytestmark = pytest.mark.asyncio
KEY = SecretStr("test-provider-credential")
REQUEST = ChatRequest(
    model="openai-chat",
    messages=[Message(role="system", content="brief"), Message(role="user", content="hi")],
    max_tokens=5,
    temperature=0.4,
    top_p=0.9,
)
RESPONSE = {
    "id": "upstream-id",
    "model": "configured-model-2026-01-01",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hi", "annotations": []},
            "finish_reason": "stop",
        }
    ],
}


@pytest.mark.parametrize(
    ("original", "malformed"),
    [
        ('"finish_reason":"stop"', '"finish_reason":"length","finish_reason":"stop"'),
        ('"content":', '"content":"private","content":'),
        ('"index":0', '"index":false'),
        ('"index":0', '"index":0.0'),
        ('"annotations":[]', '"annotations":[NaN]'),
    ],
)
async def test_reject_ambiguous_provider_json(original: str, malformed: str) -> None:
    raw = json.dumps(RESPONSE, separators=(",", ":"))
    assert original in raw
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, content=raw.replace(original, malformed))
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderUnavailable) as exc:
            await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)
        assert "private" not in str(exc.value)


async def test_fake_determinism_and_latency() -> None:
    fake = FakeProvider(latency_ms=10000)
    task = asyncio.create_task(fake.complete(REQUEST))
    await asyncio.sleep(0)
    assert not task.done() and fake.calls == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    fake.latency_ms = 0
    first = await fake.complete(REQUEST)
    assert first == await fake.complete(REQUEST)
    assert first != await fake.complete(REQUEST.model_copy(update={"temperature": 1.0}))
    # Includes the first call that started before its caller cancelled.
    assert fake.calls == 4


@pytest.mark.parametrize(
    "usage", [None, {"prompt_tokens": 12, "completion_tokens": 2, "total_tokens": 14}]
)
async def test_openai_text_contract(usage: dict[str, int] | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.openai.com/v1/chat/completions"
        assert request.method == "POST"
        assert request.headers["authorization"] == "Bearer test-provider-credential"
        assert json.loads(request.content) == {
            "model": "configured-model",
            "messages": [m.model_dump() for m in REQUEST.messages],
            "max_completion_tokens": 5,
            "temperature": 0.4,
            "top_p": 0.9,
            "stream": False,
            "store": False,
        }
        return httpx.Response(200, json=RESPONSE | {"usage": usage})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)
    assert result.model == "configured-model-2026-01-01"
    assert result.choices[0].message.content == "hi"
    assert result.model_dump()["usage"] == usage
    assert "upstream-id" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (302, ProviderUnavailable),
        (400, ProviderRejected),
        (401, ProviderUnavailable),
        (429, ProviderUnavailable),
        (500, ProviderUnavailable),
        (504, TimeoutError),
        (200, ProviderUnavailable),
        (0, TimeoutError),
        (-1, ProviderUnavailable),
    ],
)
async def test_no_retries_redirects_or_raw_errors(status: int, failure: type[Exception]) -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if status == 0:
            raise httpx.ReadTimeout("private")
        if status < 0:
            raise httpx.ConnectError("private")
        return httpx.Response(status, text="private", headers={"Location": "https://example.org"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(failure) as exc:
            await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)
        assert "private" not in str(exc.value)
        assert attempts == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(
            200, content=b" " * (MAX_RESPONSE_BYTES + 1) + json.dumps(RESPONSE).encode()
        ),
        httpx.Response(200, json=RESPONSE | {"choices": []}),
        httpx.Response(
            200,
            json=RESPONSE
            | {
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 6,
                    "total_tokens": 7,
                }
            },
        ),
    ],
)
async def test_response_bounds(response: httpx.Response) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response)) as client:
        with pytest.raises(ProviderUnavailable):
            await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)


OLLAMA = {
    "model": "local:1b",
    "done": True,
    "done_reason": "stop",
    "message": {"role": "assistant", "content": "answer"},
    "prompt_eval_count": 4,
    "eval_count": 2,
}


async def test_ollama_contract_and_unknown_usage() -> None:
    calls = 0

    def send(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url == "http://127.0.0.1:11434/api/chat"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        assert json.loads(request.content) == {
            "model": "local:1b",
            "stream": False,
            "messages": [m.model_dump() for m in REQUEST.messages],
            "options": {"temperature": 0.4, "top_p": 0.9, "num_predict": 5},
        }
        body = dict(OLLAMA)
        if calls == 2:
            del body["eval_count"]
            body["done_reason"] = "length"
        return httpx.Response(200, json=body, headers={"Set-Cookie": "session=private; Path=/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        adapter = OllamaProvider(client, "local:1b")
        first = await adapter.complete(REQUEST)
        assert first.usage and first.usage.model_dump() == {
            "prompt_tokens": 4,
            "completion_tokens": 2,
            "total_tokens": 6,
        }
        assert first.model == "local:1b" and first.choices[0].message.content == "answer"
        second = await adapter.complete(REQUEST)
        assert second.usage is None and second.choices[0].finish_reason == "length"
        assert second._partial_tokens == (4, None)
        assert "_partial_tokens" not in second.model_dump()


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "unauthorized"},
        {"done": False},
        {"done": 1},
        {"done_reason": "unknown"},
        {"eval_count": 6},
        {"prompt_eval_count": -1},
        {"message": {"role": "user", "content": "secret"}},
    ],
)
async def test_incomplete_ollama(bad: dict[str, object]) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=OLLAMA | bad))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderUnavailable) as exc:
            await OllamaProvider(client, "local:1b").complete(REQUEST)
        assert not exc.value.category.retryable and "secret" not in str(exc.value)


@pytest.mark.parametrize(
    "fault,category",
    [
        (429, Failure.RATE_LIMIT),
        (503, Failure.SERVER),
        (502, Failure.SERVER),
        (403, Failure.AUTH),
        (401, Failure.AUTH),
        (422, Failure.INVALID),
        (httpx.ConnectTimeout("private"), Failure.CONNECT),
        (httpx.ConnectError("private"), Failure.CONNECT),
        (httpx.ReadError("private"), Failure.AMBIGUOUS),
        (httpx.WriteError("private"), Failure.AMBIGUOUS),
    ],
)
async def test_failure_categories(fault: int | httpx.HTTPError, category: Failure) -> None:
    def send(request: httpx.Request) -> httpx.Response:
        if isinstance(fault, httpx.HTTPError):
            raise fault
        return httpx.Response(fault, text="private", headers={"Retry-After": "7"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        with pytest.raises(ProviderUnavailable) as exc:
            await OpenAIProvider(client, KEY, "test").complete(REQUEST)
        assert exc.value.category == category
        assert exc.value.retry_after == (7 if fault == 429 else None)
        assert "private" not in str(exc.value)


async def test_retry_after_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: 1)
    assert retry_after("Thu, 01 Jan 1970 00:00:10 GMT") == 9
    assert retry_after("Thu, 01 Jan 1970 00:00:00 GMT") == 0
    assert retry_after("malformed") is None
    assert retry_after("-1") is None
    assert retry_after("Thu, 01 Jan 1970 00:00:10") is None


@pytest.mark.parametrize(
    ("value", "delay"),
    [
        ("Thu, 01 Jan 1970 00:02:01 GMT", 120),
        ("Thursday, 01-Jan-70 00:02:01 GMT", 120),
        ("Thu Jan  1 00:02:01 1970", 120),
        ("Thu Jan 15 00:02:01 1970", 120 + 14 * 86400),
    ],
)
async def test_retry_after_http_dates_enforce_deadline(
    value: str, delay: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "time", lambda: 1)
    attempts = 0

    def reject(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, headers={"Retry-After": value})

    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://localhost/test"),
        redis_url=SecretStr("redis://localhost"),
        provider_max_attempts=2,
        breaker_threshold=5,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(reject)) as client:
        provider = OpenAIProvider(client, KEY, "test")
        router = Router([provider], settings, Metrics())
        with pytest.raises(GatewayError) as exc:
            await router.generate((provider,), REQUEST, time.perf_counter() + 2, 1)
        assert (exc.value.status, attempts) == (504, 1)
        assert retry_after(value) == delay


@pytest.mark.parametrize("adapter", ["openai", "ollama"])
@pytest.mark.parametrize("field", ["error", "tool_calls", "function_call", "refusal", "audio"])
async def test_contradictory_success_is_ambiguous(adapter: str, field: str) -> None:
    message = {"role": "assistant", "content": "partial"}
    raw: dict[str, object] = {"model": "test"}
    if field == "error":
        raw[field] = {"message": "private"}
    else:
        message[field] = "private"
    if adapter == "ollama":
        raw.update(done=True, done_reason="stop", message=message)
    else:
        raw.update(choices=[{"index": 0, "message": message, "finish_reason": "stop"}])
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=raw))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = (
            OllamaProvider(client, "test")
            if adapter == "ollama"
            else OpenAIProvider(client, KEY, "test")
        )
        with pytest.raises(ProviderUnavailable) as exc:
            await provider.complete(REQUEST)
        assert exc.value.category == Failure.AMBIGUOUS
        assert "private" not in str(exc.value)


async def test_provider_wire_logs_are_private(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    def send(request: httpx.Request) -> httpx.Response:
        logging.getLogger("httpcore.http11").debug("private-response-header")
        return httpx.Response(503, extensions={"reason_phrase": b"private-reason"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        with pytest.raises(ProviderUnavailable):
            await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)
        assert "private-" not in caplog.text
        await client.get("https://example.org/unrelated")
        assert "unrelated" in caplog.text


async def test_connection_error_after_headers_is_ambiguous() -> None:
    class Interrupted(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'{"model":'
            raise httpx.ConnectError("private")

        async def aclose(self) -> None:
            self.closed = True

    body = Interrupted()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderUnavailable) as exc:
            await OpenAIProvider(client, KEY, "configured-model").complete(REQUEST)
        assert body.closed
        assert exc.value.category == Failure.AMBIGUOUS


async def test_cancelled_response_closes_and_client_recovers() -> None:
    started = asyncio.Event()

    class Blocked(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            started.set()
            await asyncio.Event().wait()
            yield b""

        async def aclose(self) -> None:
            self.closed = True

    body = Blocked()

    def send(request: httpx.Request) -> httpx.Response:
        if started.is_set():
            return httpx.Response(200, json=RESPONSE)
        return httpx.Response(200, stream=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client, asyncio.timeout(3):
        provider = OpenAIProvider(client, KEY, "configured-model")
        pending = asyncio.create_task(provider.complete(REQUEST))
        await started.wait()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert body.closed and not client.is_closed
        assert (await provider.complete(REQUEST)).model == RESPONSE["model"]
    assert client.is_closed


@pytest.mark.parametrize("stage", ["complete", "error", "reading", "stalled"])
async def test_cancelled_real_pool_recovers(stage: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from httpcore._backends.anyio import AnyIOStream

    from app.providers.http import ProviderTransport

    stalled = asyncio.Event()
    original = AnyIOStream.aclose

    async def stall(stream: AnyIOStream) -> None:
        await original(stream)
        if not stalled.is_set():
            stalled.set()
            await asyncio.sleep(3)

    if stage == "stalled":
        monkeypatch.setattr(AnyIOStream, "aclose", stall)
    transport = ProviderTransport(1)
    partial = stage in {"reading", "stalled"}

    # A mock stream cannot detect a connection left active in HTTPcore.
    requests = 0
    reading = asyncio.Event()
    body = json.dumps(OLLAMA).encode()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal requests
        try:
            while True:
                headers = await reader.readuntil(b"\r\n\r\n")
                size = headers.lower().split(b"content-length: ")[1].split(b"\r")[0]
                await reader.readexactly(int(size))
                requests += 1
                status = b"503 Busy" if requests == 1 and stage == "error" else b"200 OK"
                head = b"HTTP/1.1 %s\r\nContent-Length: %d\r\n\r\n" % (status, len(body))
                writer.write(head + (body[:1] if requests == 1 and partial else body))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def interrupt(response: httpx.Response) -> None:
        if requests == 1:
            if partial:
                reading.set()
            else:
                task = asyncio.current_task()
                assert task is not None
                asyncio.get_running_loop().call_soon(task.cancel)

    async with (
        asyncio.timeout(5),
        await asyncio.start_server(serve, "127.0.0.1", 0) as server,
        httpx.AsyncClient(
            trust_env=False,
            transport=transport if stage == "stalled" else None,
            limits=httpx.Limits(max_connections=1),
            timeout=1,
            event_hooks={"response": [interrupt]},
        ) as client,
    ):
        provider = OllamaProvider(client, "local:1b")
        provider.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/api/chat"
        pending = asyncio.create_task(provider.complete(REQUEST))
        if partial:
            await reading.wait()
            pending.cancel()
            asyncio.get_running_loop().call_soon(pending.cancel)
        async with asyncio.timeout(1):
            with pytest.raises(asyncio.CancelledError):
                await pending
        if stage == "stalled":
            assert stalled.is_set() and transport.pool is None
        for _ in range(2):
            assert (await provider.complete(REQUEST)).model == "local:1b"
        assert requests == 3


@pytest.mark.parametrize("reason", ["cancel", "deadline"])
async def test_stop_before_http_dispatch(reason: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    now = time.perf_counter()
    monkeypatch.setattr(time, "perf_counter", lambda: now)

    def send(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=OLLAMA)

    def expire() -> None:
        nonlocal now
        now += 10

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        provider = OllamaProvider(client, "local:1b")

        async def generate() -> None:
            async with deadline_timeout(now + 2):
                task = asyncio.current_task()
                assert task is not None
                asyncio.get_running_loop().call_soon(task.cancel if reason == "cancel" else expire)
                await provider.complete(REQUEST)

        with pytest.raises(asyncio.CancelledError if reason == "cancel" else TimeoutError):
            await asyncio.create_task(generate())
        assert calls == 0


@pytest.mark.parametrize("stalled", [False, True])
async def test_close_is_joined_and_bounded(stalled: bool) -> None:
    closing, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class DelayedClose(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield json.dumps(OLLAMA).encode()

        async def aclose(self) -> None:
            closing.set()
            try:
                await release.wait()
            finally:
                finished.set()

    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=DelayedClose()))
    async with httpx.AsyncClient(transport=transport) as client, asyncio.timeout(2):
        provider = OllamaProvider(client, "local:1b")
        pending = asyncio.create_task(provider.complete(REQUEST))
        await closing.wait()
        if stalled:
            with pytest.raises(TimeoutError):
                await pending
        else:
            for _ in range(2):
                pending.cancel()
                await asyncio.sleep(0)
            assert not finished.is_set() and not pending.done()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await pending
        assert finished.is_set()


@pytest.mark.parametrize("model", ["unapproved", "approved-2025-99-99", "approved-２０２５-01-01"])
async def test_openai_rejects_unapproved_model(model: str) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=RESPONSE | {"model": model}))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderUnavailable) as exc:
            await OpenAIProvider(client, KEY, "approved").complete(REQUEST)
        assert not exc.value.category.retryable


async def test_stalled_real_pool_retired_without_interrupting_peer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gc
    import weakref

    from httpcore._backends.anyio import AnyIOStream

    from app.providers.http import ProviderTransport

    hold = asyncio.Event()
    ready = asyncio.Event()
    calls = 0

    async def respond(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal calls
        try:
            header = await reader.readuntil(b"\r\n\r\n")
            length = int(header.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
            await reader.readexactly(length)
            calls += 1
            if calls == 1:
                ready.set()
                await hold.wait()
            if 2 <= calls <= 4 and not hold.is_set():
                writer.write(b"HTTP/1.1 503 Busy\r\nContent-Length: 2\r\n\r\n{}")
            else:
                data = json.dumps(OLLAMA).encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\n"
                    + f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                    + data
                )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    closing_stream = asyncio.Event()
    original = AnyIOStream.aclose

    async def delay(stream: AnyIOStream) -> None:
        closing_stream.set()
        await original(stream)
        await asyncio.sleep(0.25)

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    transport = ProviderTransport(2)
    async with server, httpx.AsyncClient(transport=transport) as client, asyncio.timeout(6):
        provider = OllamaProvider(client, "local:1b")
        provider.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/api/chat"
        peer = asyncio.create_task(provider.complete(REQUEST))
        await ready.wait()
        refs = []
        try:
            with monkeypatch.context() as fault:
                fault.setattr(AnyIOStream, "aclose", delay)
                for _ in range(3):
                    closing_stream.clear()
                    pending = asyncio.create_task(provider.complete(REQUEST))
                    await closing_stream.wait()
                    assert transport.pool is not None
                    refs.append(weakref.ref(transport.pool.transport))
                    with pytest.raises(TimeoutError):
                        await pending
                    del pending
                    assert transport.pool is None
            assert refs[0]() is not None
        finally:
            hold.set()
        assert (await peer).model == "local:1b"
        for _ in range(2):
            assert (await provider.complete(REQUEST)).model == "local:1b"
        assert calls == 6
        await asyncio.sleep(0)
        gc.collect()
        assert all(ref() is None for ref in refs)
