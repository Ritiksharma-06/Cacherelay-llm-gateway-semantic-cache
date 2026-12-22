"""Public text-only API. Never coerce unsupported generation settings."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

type Alias = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Message(Input):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=16384)


class ChatRequest(Input):
    model: Alias
    messages: list[Message] = Field(min_length=1, max_length=64)
    max_tokens: int = Field(default=256, ge=1, le=4096)
    temperature: float = Field(default=1.0, ge=0, le=2)
    top_p: float = Field(default=1.0, gt=0, le=1)
    stream: bool = Field(default=False, json_schema_extra={"const": False})

    @field_validator("stream")
    @classmethod
    def require_non_streaming(cls, value: bool) -> bool:
        if value:
            raise ValueError("Streaming is unsupported")
        return value


class InvalidateTenant(Input):
    scope: Literal["tenant"]


class InvalidateModel(Input):
    model: Alias


class Usage(BaseModel):
    model_config = ConfigDict(strict=True)
    prompt_tokens: int = Field(ge=0, le=2147483647)
    completion_tokens: int = Field(ge=0, le=2147483647)
    total_tokens: int = Field(ge=0, le=4294967294)


class AssistantMessage(BaseModel):
    role: Literal["assistant"]
    content: str = Field(max_length=65536)


class Choice(BaseModel):
    index: Literal[0]
    message: AssistantMessage
    finish_reason: Literal["stop", "length", "content_filter"]

    @field_validator("index", mode="before")
    @classmethod
    def require_integer_index(cls, value: object) -> int:
        # Literal[0] alone also accepts false and 0.0 by equality.
        if type(value) is not int:
            raise ValueError("Choice index must be an integer")
        return value


class Completion(BaseModel):
    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    choices: list[Choice]
    usage: Usage | None


class Model(BaseModel):
    id: str
    object: Literal["model"] = "model"
    created: int
    owned_by: str = "cacherelay"


class ModelList(BaseModel):
    object: Literal["list"] = "list"
    data: list[Model]


class ErrorDetail(BaseModel):
    message: str
    type: str
    code: str
    param: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
