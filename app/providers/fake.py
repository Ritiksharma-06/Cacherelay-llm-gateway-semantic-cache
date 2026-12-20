import asyncio
import hashlib

from app.api.schemas import AssistantMessage, ChatRequest, Choice, Usage
from app.providers.base import Failure, Generation, ProviderRejected, ProviderUnavailable


class FakeProvider:
    name = "fake"
    model = "fake-v1"

    def __init__(self, latency_ms: int = 0, failure: str = "none") -> None:
        self.latency_ms = latency_ms
        self.failure = failure
        self.calls = 0

    async def complete(self, request: ChatRequest) -> Generation:
        self.calls += 1
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        if self.failure == "timeout":
            raise TimeoutError
        if self.failure == "rejected":
            raise ProviderRejected
        if self.failure in Failure:
            raise ProviderUnavailable(Failure(self.failure))
        if self.failure != "none":
            raise ProviderUnavailable

        # Synthetic whitespace tokens. Never reflect a prompt in the fake answer.
        prompt = sum(len(m.content.split()) for m in request.messages)
        digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()[:16]
        return Generation(
            model=self.model,
            choices=[
                Choice(
                    index=0,
                    finish_reason="stop",
                    message=AssistantMessage(role="assistant", content=f"fake-{digest}"),
                )
            ],
            usage=Usage(prompt_tokens=prompt, completion_tokens=1, total_tokens=prompt + 1),
        )
