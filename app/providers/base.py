from datetime import date
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field, PrivateAttr

from app.api.schemas import ChatRequest, Choice, Usage


def matches_model(provider: str, configured: str, actual: str) -> bool:
    if actual == configured:
        return True
    if provider != "openai" or not actual.startswith(configured + "-"):
        return False
    # A versioned snapshot may resolve a configured OpenAI alias.
    suffix = actual[len(configured) + 1 :]
    try:
        return date.fromisoformat(suffix).isoformat() == suffix
    except ValueError:
        return False


class Generation(BaseModel):
    model: str = Field(min_length=1, max_length=256)
    choices: list[Choice] = Field(min_length=1, max_length=1)
    usage: Usage | None = None
    # Preserve partial provider reports without changing the public/cache contract.
    _partial_tokens: tuple[int | None, int | None] = PrivateAttr(default=(None, None))


class FallbackGeneration(Generation):
    """Internal marker set only by the router. Never eligible for publication."""

    provider: str = Field(exclude=True)
    configured_model: str = Field(exclude=True)


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def complete(self, request: ChatRequest) -> Generation: ...


class Failure(StrEnum):
    CONNECT = "connect"
    RATE_LIMIT = "rate_limit"
    AUTH = "auth"
    INVALID = "invalid"
    SERVER = "server"
    AMBIGUOUS = "ambiguous"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"

    @property
    def retryable(self) -> bool:
        # Only positive evidence that generation never started.
        return self in {Failure.CONNECT, Failure.RATE_LIMIT}


class ProviderUnavailable(Exception):
    # Missing evidence must never opt an adapter into failover. UNAVAILABLE
    # is reserved for a known outage before dispatch.
    def __init__(
        self, category: Failure = Failure.AMBIGUOUS, retry_after: float | None = None
    ) -> None:
        super().__init__(category.value)
        self.category = category
        self.retry_after = retry_after


class ProviderRejected(ProviderUnavailable):
    def __init__(self) -> None:
        super().__init__(Failure.INVALID)
