import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.api.schemas import ChatRequest, Message
from app.providers.base import ProviderRejected, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.providers.openai import MAX_RESPONSE_BYTES, OpenAIProvider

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
    "model": "actual-model-version",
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
    assert result.model == "actual-model-version"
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
