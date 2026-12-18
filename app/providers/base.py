from typing import Protocol

from pydantic import BaseModel, Field

from app.api.schemas import ChatRequest, Choice, Usage


class Generation(BaseModel):
    model: str = Field(min_length=1, max_length=256)
    choices: list[Choice] = Field(min_length=1, max_length=1)
    usage: Usage | None = None


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def complete(self, request: ChatRequest) -> Generation: ...


class ProviderUnavailable(Exception):
    pass


class ProviderRejected(Exception):
    pass
