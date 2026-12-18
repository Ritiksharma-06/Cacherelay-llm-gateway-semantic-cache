from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Timeout = Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)]
PoolSize = Annotated[int, Field(ge=1, le=256)]


class Settings(BaseSettings):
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
