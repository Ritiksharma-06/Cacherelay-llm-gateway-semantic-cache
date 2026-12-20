import httpx
from pydantic import SecretStr

from app.api.schemas import ChatRequest
from app.providers.base import Generation, ProviderUnavailable, matches_model
from app.providers.http import MAX_RESPONSE_BYTES as MAX_RESPONSE_BYTES
from app.providers.http import HTTPProvider


class OpenAIProvider(HTTPProvider):
    name = "openai"

    def __init__(self, client: httpx.AsyncClient, key: SecretStr, model: str) -> None:
        super().__init__(client, model)
        self.key = key

    async def complete(self, request: ChatRequest) -> Generation:
        payload = request.model_dump(exclude={"model", "max_tokens"})
        payload.update(model=self.model, max_completion_tokens=request.max_tokens, store=False)
        raw = await self.post(
            "https://api.openai.com/v1/chat/completions",
            payload,
            {"Authorization": f"Bearer {self.key.get_secret_value()}"},
        )
        try:
            result = Generation.model_validate(raw, strict=True)
        except ValueError:
            raise ProviderUnavailable from None
        if not matches_model(self.name, self.model, result.model):
            raise ProviderUnavailable
        if result.usage and (
            result.usage.completion_tokens > request.max_tokens
            or result.usage.total_tokens
            != result.usage.prompt_tokens + result.usage.completion_tokens
        ):
            raise ProviderUnavailable
        return result
