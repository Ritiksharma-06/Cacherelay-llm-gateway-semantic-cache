from dataclasses import replace
from uuid import UUID

import pytest

from app.api.schemas import ChatRequest, Message
from app.cache.identity import cache_key, eligible
from app.core.errors import GatewayError
from app.db.identity import Identity
from app.providers.fake import FakeProvider

USER = Identity(UUID(int=1), UUID(int=2), "member", frozenset({"fake-chat"}), 1, 1, 1, 1, 1, 600)
REQUEST = ChatRequest(
    model="fake-chat",
    messages=[
        Message(role="system", content="brief"),
        Message(role="user", content="Café !"),
    ],
    temperature=0,
)
EPOCHS = ("a" * 32, "b" * 32)


def digest(request: ChatRequest = REQUEST, identity: Identity = USER) -> str:
    return cache_key(identity, request, FakeProvider(), 1, EPOCHS).fingerprint


def test_canonical_defaults_and_field_order() -> None:
    reordered = ChatRequest.model_validate_json(
        '{"temperature":0.0,"stream":false,"messages":[{"content":"brief","role":"system"},'
        '{"content":"Caf\\u00e9 !","role":"user"}],"top_p":1,"max_tokens":256,"model":"fake-chat"}'
    )
    assert digest(reordered) == digest()
    # Changing these bytes requires an explicit format/version decision.
    assert digest() == "8e668dffa436bdbf384a66a4929982e421e42d008c757e2caf8a845354f03b9a"
    key = cache_key(USER, REQUEST, FakeProvider(), 1, EPOCHS)
    assert key.entry == "cache:exact:v1:" + digest()
    assert key.lease == "lease:v1:" + digest()


@pytest.mark.parametrize(
    "change",
    [
        {"model": "other"},
        {"max_tokens": 1},
        {"temperature": 0.01},
        {"top_p": 0.99},
        {"messages": list(reversed(REQUEST.messages))},
        {"messages": REQUEST.messages[1:]},
        {"messages": [Message(role="assistant", content="brief"), REQUEST.messages[1]]},
        {"messages": [Message(role="system", content="long"), REQUEST.messages[1]]},
    ],
)
def test_request_identity(change: dict[str, object]) -> None:
    assert digest(REQUEST.model_copy(update=change)) != digest()


@pytest.mark.parametrize(
    "text", ["Café!", "café !", "Cafe\u0301 !", "Café ! ", "Café ?", "Café\n!"]
)
def test_text_preserved(text: str) -> None:
    altered = REQUEST.model_copy(deep=True)
    altered.messages[1].content = text
    assert digest(altered) != digest()


def test_scope_policy_route_and_generations() -> None:
    for identity in (
        replace(USER, key_id=UUID(int=3)),
        replace(USER, tenant_id=UUID(int=3)),
        replace(USER, role="admin"),
        replace(USER, version=2),
        replace(USER, exact_ttl_seconds=3),
    ):
        assert digest(identity=identity) != digest()
    provider = FakeProvider()
    for epochs in (("c" * 32, EPOCHS[1]), (EPOCHS[0], "d" * 32)):
        assert cache_key(USER, REQUEST, provider, 1, epochs).fingerprint != digest()
    assert cache_key(USER, REQUEST, provider, 2, EPOCHS).fingerprint != digest()
    provider.name = "other"
    assert cache_key(USER, REQUEST, provider, 1, EPOCHS).fingerprint != digest()
    provider.name, provider.model = "fake", "fake-v2"
    assert cache_key(USER, REQUEST, provider, 1, EPOCHS).fingerprint != digest()


@pytest.mark.parametrize(
    ("name", "old_fingerprint"),
    [
        ("openai", "42010047f35e3ac946ef5ab5cbcab18e08819366ea47c3baf763ef754a2e4add"),
        ("ollama", "6e66720c026e25538a422377dfcc09f412aa19c96140b97d4ae49cb770172abd"),
    ],
)
def test_legacy_http_responses_are_unreachable(name: str, old_fingerprint: str) -> None:
    provider = FakeProvider()
    provider.name = name
    assert cache_key(USER, REQUEST, provider, 1, EPOCHS).fingerprint != old_fingerprint


def test_requires_both_permissions() -> None:
    assert eligible(USER, REQUEST, "exact")
    assert not eligible(USER, REQUEST, "off")
    assert not eligible(USER, REQUEST.model_copy(update={"temperature": 1.0}), "exact")
    with pytest.raises(GatewayError) as denied:
        eligible(replace(USER, exact_ttl_seconds=0), REQUEST, "exact")
    assert denied.value.status == 403
