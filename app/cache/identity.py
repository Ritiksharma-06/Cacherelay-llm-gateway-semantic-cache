"""The canonical request is transient. Only its digest goes to Redis."""

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from app.api.schemas import ChatRequest
from app.cache.faq import WORKLOAD
from app.core.errors import forbidden
from app.db.identity import Identity
from app.providers.base import Provider

FORMAT = 1


def eligible(identity: Identity, request: ChatRequest, mode: str) -> bool:
    if mode == "semantic" and identity.semantic_workload != WORKLOAD:
        raise forbidden()
    if mode not in {"exact", "semantic"}:
        return False
    if not 1 <= identity.exact_ttl_seconds <= 86400:
        raise forbidden()
    return request.temperature == 0 and not request.stream


def epoch_keys(tenant_id: UUID, alias: str) -> tuple[str, str]:
    prefix = f"epoch:{{{tenant_id}}}"
    return f"{prefix}:tenant", f"{prefix}:model:{alias}"


@dataclass(frozen=True, slots=True)
class CacheKey:
    epochs: tuple[str, str]
    generations: tuple[str, str]
    fingerprint: str
    provider: str
    model: str
    ttl_ms: int
    max_tokens: int

    @property
    def entry(self) -> str:
        return f"cache:exact:v{FORMAT}:{self.fingerprint}"

    @property
    def lease(self) -> str:
        return f"lease:v{FORMAT}:{self.fingerprint}"


def cache_key(
    identity: Identity,
    request: ChatRequest,
    provider: Provider,
    route_version: int,
    generations: tuple[str, str],
) -> CacheKey:
    # Policy version also versions the approved workload/data. All system
    # prompts are currently part of the validated, ordered message history.
    route: list[str | int] = [provider.name, provider.model, route_version]
    if provider.name in {"openai", "ollama"}:
        # Older responses discarded error/tool fields before publication.
        # Their normalized text cannot be revalidated, including FAQ seeds.
        route.append("text-v2")
    canonical = json.dumps(
        {
            "format": FORMAT,
            "tenant": identity.tenant_id.hex,
            "key": identity.key_id.hex,
            "role": identity.role,
            "policy": identity.version,
            "ttl": identity.exact_ttl_seconds,
            "route": route,
            "generations": generations,
            "request": request.model_dump(mode="json"),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return CacheKey(
        epoch_keys(identity.tenant_id, request.model),
        generations,
        hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        provider.name,
        provider.model,
        identity.exact_ttl_seconds * 1000,
        request.max_tokens,
    )
