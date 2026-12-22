from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.api.schemas import Alias
from app.core.json import decode_json

Timeout = Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)]
PoolSize = Annotated[int, Field(ge=1, le=256)]


class RouteRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    primary: Alias
    fallbacks: tuple[Alias, ...] = Field(default=(), max_length=4)
    max_tokens: int = Field(default=4096, ge=1, le=4096)
    system_messages: bool = True
    multi_turn: bool = True


class Price(BaseModel):
    """USD per million tokens. The operator owns version uniqueness."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Alias
    input: Decimal = Field(ge=0, max_digits=14, decimal_places=6)
    output: Decimal = Field(ge=0, max_digits=14, decimal_places=6)


class Settings(BaseSettings):
    usage_prices: Annotated[dict[str, Price], NoDecode] = Field(
        default_factory=dict, max_length=128
    )
    usage_queue_size: int = Field(default=1024, ge=1, le=8192)
    trace_sample_ratio: float = Field(default=0.05, ge=0, le=1, allow_inf_nan=False)
    trace_endpoint: str | None = Field(
        default=None, pattern=r"^https?://[a-zA-Z0-9_.-]+(:[0-9]{1,5})?/v1/traces$"
    )
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", frozen=True, hide_input_in_errors=True
    )

    redis_url: SecretStr
    database_url: SecretStr
    redis_max_connections: PoolSize = 16
    redis_connect_timeout_seconds: Timeout = 2
    redis_socket_timeout_seconds: Timeout = 2
    db_pool_size: PoolSize = 5
    db_max_overflow: int = Field(default=2, ge=0, le=64)
    db_pool_timeout_seconds: Timeout = 3
    health_check_timeout_seconds: Timeout = 3
    request_timeout_seconds: Timeout = 30
    provider_timeout_seconds: Timeout = 25
    provider_concurrency: PoolSize = 8
    model_routes: Annotated[dict[Alias, RouteRule], NoDecode] = Field(
        default_factory=dict, max_length=64
    )
    provider_max_attempts: int = Field(default=2, ge=1, le=5)
    breaker_threshold: int = Field(default=5, ge=1, le=100)
    breaker_cooldown_seconds: Timeout = 15
    max_inflight_requests: PoolSize = 64
    cache_timeout_seconds: float = Field(default=0.1, gt=0, le=2, allow_inf_nan=False)
    cache_max_entry_bytes: int = Field(default=131072, ge=1024, le=524288)
    cache_route_version: int = Field(default=1, ge=1, le=2147483647)
    semantic_model_dir: str | None = None
    embedding_timeout_seconds: Timeout = 1
    fake_latency_ms: int = Field(default=0, ge=0, le=60000)
    fake_failure: Literal[
        "none",
        "unavailable",
        "timeout",
        "rejected",
        "connect",
        "rate_limit",
        "auth",
        "server",
        "ambiguous",
    ] = "none"
    ollama_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    ollama_host: Literal["127.0.0.1", "host.docker.internal"] = "127.0.0.1"
    cacherelay_openai_api_key: SecretStr | None = None
    openai_model: str = Field(default="gpt-4o-mini", pattern=r"^[A-Za-z0-9._-]{1,128}$")
    metrics_token: SecretStr | None = None

    @field_validator("usage_prices")
    @classmethod
    def check_prices(cls, prices: dict[str, Price]) -> dict[str, Price]:
        for key in prices:
            parts = key.split("/", 2)
            if (
                len(parts) != 3
                or parts[0] not in {"generation", "embedding"}
                or not 1 <= len(parts[1]) <= 32
                or not 1 <= len(parts[2]) <= 256
                or not key.isascii()
                or not key.isprintable()
                or " " in key
            ):
                raise ValueError("Expected kind/provider/model price keys")
        return prices

    @field_validator("model_routes", "usage_prices", mode="before")
    @classmethod
    def decode_mapping(cls, value: object, info: ValidationInfo) -> object:
        # A duplicate rule or destination must not silently override policy.
        if not isinstance(value, str):
            return value
        return decode_json(value.encode(), decimal_numbers=info.field_name == "usage_prices")

    @field_validator("cacherelay_openai_api_key", "metrics_token")
    @classmethod
    def check_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            raw = value.get_secret_value()
            if not (
                16 <= len(raw) <= 512 and raw.isascii() and raw.isprintable() and " " not in raw
            ):
                raise ValueError("Expected a secret of 16 to 512 printable non-space ASCII bytes")
        return value

    @field_validator("redis_url", "database_url")
    @classmethod
    def validate_endpoint(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        redis = info.field_name == "redis_url"
        schemes = {"redis", "rediss"} if redis else {"postgresql+asyncpg"}
        raw = value.get_secret_value()
        try:
            url = urlsplit(raw)
            port = url.port
        except ValueError:
            raise ValueError("Invalid service URL or port") from None

        # urlsplit normalizes whitespace and splits at the last @. Drivers can
        # interpret the same input differently. Require encoded credentials.
        if (
            url.scheme not in schemes
            or not raw.startswith(f"{url.scheme}://")
            or not url.hostname
            or any(c.isspace() or not c.isprintable() for c in raw)
            or url.netloc.count("@") > 1
            or url.netloc.endswith(":")
            or port == 0
            or "?" in raw
            or "#" in raw
        ):
            raise ValueError("Invalid service URL or connection options")

        database = url.path.removeprefix("/")
        if redis and database and not database.isdecimal():
            raise ValueError("Redis database must be a nonnegative integer")
        if not redis and (not database or "/" in database):
            raise ValueError("Expected one PostgreSQL database name")
        return value
