from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def local_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("REDIS_URL", "redis://:example-secret@localhost:6379/0")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:example-secret@localhost/test")


def test_environment_overrides_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text("DB_POOL_SIZE=7\n", encoding="utf-8")
    assert Settings().db_pool_size == 7
    monkeypatch.setenv("DB_POOL_SIZE", "9")
    settings = Settings()
    assert settings.db_pool_size == 9
    assert "example-secret" not in repr(settings)
    assert "example-secret" not in settings.model_dump_json()


def test_provider_and_scrape_secrets_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CACHERELAY_OPENAI_API_KEY", "test-private-provider-token")
    monkeypatch.setenv("METRICS_TOKEN", "test-private-scrape-token")
    settings = Settings()
    assert settings.cacherelay_openai_api_key is not None
    assert settings.metrics_token is not None
    assert "test-private" not in repr(settings) + settings.model_dump_json()


def test_route_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "MODEL_ROUTES",
        '{"support":{"primary":"fake-chat","fallbacks":["ollama-chat"],"max_tokens":128}}',
    )
    rule = Settings().model_routes["support"]
    assert rule.primary == "fake-chat" and rule.fallbacks == ("ollama-chat",)
    assert rule.max_tokens == 128


@pytest.mark.parametrize("name", ["REDIS_URL", "DATABASE_URL"])
def test_missing_endpoint(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError) as exc:
        Settings()
    assert "example-secret" not in str(exc.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDIS_URL", "https://example-secret@host"),
        ("REDIS_URL", "redis://host:65536/0"),
        ("REDIS_URL", "redis://host/0?max_connections=999999"),
        ("REDIS_URL", "redis:///0"),
        ("REDIS_URL", "redis://host/-1"),
        ("REDIS_URL", "redis://bad host/0"),
        ("DATABASE_URL", "postgresql://host/db"),
        ("DATABASE_URL", "postgresql+asyncpg://host/"),
        ("DATABASE_URL", " postgresql+asyncpg://host/db"),
        ("DATABASE_URL", "postgresql+asyncpg://user:example-secret@extra@host/db"),
        ("DATABASE_URL", "postgresql+asyncpg://host:/db"),
        ("DB_POOL_SIZE", "0"),
        ("PROVIDER_MAX_ATTEMPTS", "6"),
        ("BREAKER_THRESHOLD", "0"),
        ("BREAKER_COOLDOWN_SECONDS", "nan"),
        ("OLLAMA_HOST", "untrusted.example"),
        ("MODEL_ROUTES", '{"bad/alias":{"primary":"fake-chat"}}'),
        ("MODEL_ROUTES", '{"chat":{"primary":"fake-chat","primary":"openai-chat"}}'),
        (
            "MODEL_ROUTES",
            '{"chat":{"primary":"fake-chat","fallbacks":[],"fallbacks":["openai-chat"]}}',
        ),
        ("MODEL_ROUTES", '{"chat":{"primary":"fake-chat","url":"test"}}'),
        ("DB_MAX_OVERFLOW", "-1"),
        ("REDIS_MAX_CONNECTIONS", "0"),
        ("HEALTH_CHECK_TIMEOUT_SECONDS", "0"),
        ("DB_POOL_TIMEOUT_SECONDS", "inf"),
        ("REDIS_SOCKET_TIMEOUT_SECONDS", "-1"),
        ("REQUEST_TIMEOUT_SECONDS", "nan"),
        ("PROVIDER_TIMEOUT_SECONDS", "0"),
        ("PROVIDER_CONCURRENCY", "-1"),
        ("MAX_INFLIGHT_REQUESTS", "257"),
        ("CACHE_TIMEOUT_SECONDS", "0"),
        ("CACHE_MAX_ENTRY_BYTES", "524289"),
        ("CACHE_ROUTE_VERSION", "0"),
        ("FAKE_LATENCY_MS", "-1"),
        ("FAKE_FAILURE", "random"),
        ("OPENAI_MODEL", "https://example-secret"),
        ("CACHERELAY_OPENAI_API_KEY", "example-secret"),
        ("METRICS_TOKEN", "example-secret"),
    ],
)
def test_invalid_settings(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as exc:
        Settings()
    assert "example-secret" not in str(exc.value)


@pytest.mark.parametrize("literal", ["-1e-999", "1.00000000000000001"])
def test_price_precision_cannot_be_rounded_away(
    literal: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "USAGE_PRICES",
        '{"generation/fake/fake-v1":{"version":"example","input":' + literal + ',"output":0}}',
    )
    with pytest.raises(ValidationError):
        Settings()
