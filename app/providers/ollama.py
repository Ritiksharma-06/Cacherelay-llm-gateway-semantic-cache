from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.api.schemas import AssistantMessage, ChatRequest, Choice, Usage
from app.providers.base import Generation, ProviderUnavailable
from app.providers.http import HTTPProvider


class _Response(BaseModel):
    model: str
    done: bool
    done_reason: Literal["stop", "length"]
    message: AssistantMessage
    prompt_eval_count: int | None = Field(default=None, ge=0, le=2147483647)
    eval_count: int | None = Field(default=None, ge=0, le=2147483647)


class OllamaProvider(HTTPProvider):
    name = "ollama"

    def __init__(self, client: httpx.AsyncClient, model: str, host: str = "127.0.0.1") -> None:
        super().__init__(client, model)
        self.url = f"http://{host}:11434/api/chat"

    async def complete(self, request: ChatRequest) -> Generation:
        raw = await self.post(
            self.url,
            {
                "model": self.model,
                "messages": [m.model_dump() for m in request.messages],
                "stream": False,
                "options": {
                    "num_predict": request.max_tokens,
                    "temperature": request.temperature,
                    "top_p": request.top_p,
                },
            },
        )
        try:
            response = _Response.model_validate(raw, strict=True)
        except ValueError:
            raise ProviderUnavailable from None
        prompt, output = response.prompt_eval_count, response.eval_count
        if (
            not response.done
            or response.model != self.model
            or (output is not None and output > request.max_tokens)
        ):
            raise ProviderUnavailable
        usage = None
        if prompt is not None and output is not None:
            usage = Usage(
                prompt_tokens=prompt, completion_tokens=output, total_tokens=prompt + output
            )
        result = Generation(
            model=response.model,
            choices=[Choice(index=0, finish_reason=response.done_reason, message=response.message)],
            usage=usage,
        )
        if usage is None:
            result._partial_tokens = (prompt, output)
        return result
