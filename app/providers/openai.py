from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx
from pydantic import SecretStr

from app.api.schemas import ChatRequest
from app.core.json import decode_json
from app.providers.base import Generation, ProviderRejected, ProviderUnavailable

MAX_RESPONSE_BYTES = 512 * 1024


class OpenAIProvider:
    name = "openai"

    def __init__(self, client: httpx.AsyncClient, key: SecretStr, model: str) -> None:
        # Reuse the transport across tenants without persisting upstream sessions.
        client.cookies = CookieJar(policy=DefaultCookiePolicy(allowed_domains=()))
        self.client = client
        self.key = key
        self.model = model

    async def complete(self, request: ChatRequest) -> Generation:
        # Only send the server-selected model and the validated text subset.
        payload = request.model_dump(exclude={"model", "max_tokens"})
        payload.update(model=self.model, max_completion_tokens=request.max_tokens, store=False)
        headers = {
            "Authorization": f"Bearer {self.key.get_secret_value()}",
            "Accept-Encoding": "identity",
        }
        try:
            async with self.client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=payload,
                follow_redirects=False,
            ) as response:
                if response.status_code in (400, 422):
                    raise ProviderRejected
                if response.status_code in (408, 504):
                    raise TimeoutError
                if (
                    response.status_code != 200
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise ProviderUnavailable
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ProviderUnavailable
                    body.extend(chunk)
            result = Generation.model_validate(decode_json(body), strict=True)
            if result.usage and result.usage.completion_tokens > request.max_tokens:
                raise ProviderUnavailable
            return result
        except httpx.TimeoutException:
            raise TimeoutError from None
        except (httpx.HTTPError, ValueError):
            raise ProviderUnavailable from None
