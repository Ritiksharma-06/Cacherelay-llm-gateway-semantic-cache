"""Redis Search proposes an ID. Only an atomic read can authorize reuse."""

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from redis.asyncio import Redis
from redis.commands.search.field import NumericField, TagField, VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query
from redis.exceptions import ResponseError

from app.api.schemas import ChatRequest, Message
from app.cache.exact import COMMON, ExactCache, decode
from app.cache.faq import QUESTIONS, WORKLOAD, accept, eligible_faq, signature
from app.cache.identity import FORMAT, CacheKey, cache_key
from app.core.deadline import remaining
from app.core.json import decode_json
from app.db.identity import Identity
from app.embeddings import (
    DIM,
    VECTOR,
    VERSION,
    Embedder,
    EmbeddingBusy,
    EncodedVector,
    cosine,
    unpack,
)
from app.providers.base import Generation, Provider
from app.tracing import span
from app.usage.events import capture

# Reviewed release only. See benchmarks/faq_v1.json. No caller/config threshold.
THRESHOLD = 0.94
RELEASE = "750aa35b9b144e7c2c59bc178ec7999b74fdd6473b9d7e2d0f398379b2294253"


def approved_release(path: Path) -> bool:
    # Pin reviewed decisions and guard behavior. Machine timings may change.
    try:
        report = decode_json(path.read_bytes())
        if not isinstance(report, dict) or report.get("gate") is not True:
            return False
        fields = (
            "workload",
            "model",
            "dataset_sha256",
            "tuning",
            "held",
            "gate",
            "unlabelled_hits",
        )
        payload = [
            WORKLOAD,
            VERSION,
            THRESHOLD,
            [(q, signature(q)) for q in sorted(QUESTIONS)],
            *(report[k] for k in fields),
        ]
        encoded = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest() == RELEASE
    except (OSError, ValueError, KeyError, RecursionError):
        return False


APPROVED = approved_release(Path(__file__).resolve().parents[2] / "benchmarks/faq_v1.json")
INDEX = "cacherelay_faq_v1"
PREFIX = "cache:semantic:v1:"

# Store a reference to the exact record and inherit its absolute expiration.
# KEYS = epochs, semantic hash, exact key, owner lease.
STORE = (
    COMMON
    + """
if not current() or redis.call("GET", KEYS[5]) ~= ARGV[3] then return 0 end
local expires = redis.call("PEXPIRETIME", KEYS[4])
if expires <= now_ms() then return 0 end
redis.call("HSET", KEYS[3], "family", ARGV[4], "expires", expires,
    "question", ARGV[5], "vector", ARGV[6], "checksum", ARGV[7])
return redis.call("PEXPIREAT", KEYS[3], expires)
"""
)

# Reject stale index results, including a newly replaced exact entry.
FETCH = (
    COMMON
    + """
if not current() or redis.call("TYPE", KEYS[3]).ok ~= "hash"
    or redis.call("TYPE", KEYS[4]).ok ~= "string" then return nil end
local now = now_ms()
local expires = redis.call("PEXPIRETIME", KEYS[3])
if expires <= now or expires > now + tonumber(ARGV[4])
    or expires ~= redis.call("PEXPIRETIME", KEYS[4])
    or redis.call("HLEN", KEYS[3]) ~= 5
    or redis.call("HGET", KEYS[3], "family") ~= ARGV[3]
    or redis.call("HGET", KEYS[3], "expires") ~= tostring(expires)
    or redis.call("HSTRLEN", KEYS[3], "question") > 256
    or redis.call("HSTRLEN", KEYS[3], "vector") ~= tonumber(ARGV[5])
    or redis.call("HSTRLEN", KEYS[3], "checksum") ~= 64
    or redis.call("STRLEN", KEYS[4]) > tonumber(ARGV[6]) then return nil end
return {now, redis.call("HGET", KEYS[3], "question"),
        redis.call("HGET", KEYS[3], "vector"), redis.call("HGET", KEYS[3], "checksum"),
        redis.call("GET", KEYS[4]), expires}
"""
)


@dataclass(frozen=True)
class Context:
    identity: Identity
    request: ChatRequest
    provider: Provider
    route: int

    def key_for(self, text: str, key: CacheKey) -> CacheKey:
        messages = [Message(role="user", content=text)]
        request = self.request.model_copy(update={"messages": messages})
        return cache_key(self.identity, request, self.provider, self.route, key.generations)

    def family(self, key: CacheKey, version: str) -> str:
        # Reuse every exact boundary, substituting only the approved user text.
        base = self.key_for("<faq>", key).fingerprint
        return hashlib.sha256(
            f"{base}:{WORKLOAD}:{version}:{THRESHOLD}:{RELEASE}".encode()
        ).hexdigest()


@dataclass(frozen=True)
class Evidence:
    family: str
    text: str
    vector: bytes


def vector_checksum(family: str, fingerprint: str, vector: bytes) -> str:
    # Both digests are fixed-width. Detect mixed records after partial restores.
    return hashlib.sha256(family.encode() + fingerprint.encode() + vector).hexdigest()


class SemanticCache:
    def __init__(
        self,
        cache: ExactCache,
        embedder: Embedder,
        timeout: float,
        index: str = INDEX,
        prefix: str = PREFIX,
    ) -> None:
        self.cache = cache
        self.redis: Redis = cache.redis
        self.embedder = embedder
        self.timeout = timeout
        self.index = index
        self.prefix = prefix

    async def initialize(self) -> None:
        definition = IndexDefinition(prefix=[self.prefix], index_type=IndexType.HASH)  # type: ignore[no-untyped-call]
        try:
            await self.redis.ft(self.index).create_index(
                [
                    TagField("family"),
                    NumericField("expires"),
                    VectorField(
                        "vector",
                        "FLAT",
                        {"TYPE": "FLOAT32", "DIM": DIM, "DISTANCE_METRIC": "COSINE"},
                    ),
                ],
                definition=definition,
            )
        except ResponseError as exc:
            if "index already exists" not in str(exc).lower():
                raise
        # A KNN probe alone also succeeds against L2 and HNSW indexes.
        info = await self.redis.ft(self.index).info()  # type: ignore[no-untyped-call]
        definition_info = info["index_definition"]
        attributes = [dict(zip(row[::2], row[1::2], strict=True)) for row in info["attributes"]]
        fields = {field["identifier"]: field for field in attributes}
        vector = fields.get("vector", {})
        if (
            definition_info.get("key_type") != "HASH"
            or definition_info.get("prefixes") != [self.prefix]
            or len(attributes) != 3
            or any(f["identifier"] != f["attribute"] for f in attributes)
            or fields.get("family", {}).get("type") != "TAG"
            or fields.get("expires", {}).get("type") != "NUMERIC"
            or vector.get("type") != "VECTOR"
            or vector.get("algorithm") != "FLAT"
            or vector.get("data_type") != "FLOAT32"
            or vector.get("dim") != DIM
            or vector.get("distance_metric") != "COSINE"
        ):
            raise ValueError("Incompatible semantic index schema")
        # Exercise the actual index (also when another replica created it).
        await self.nearest(Evidence("0" * 64, "", VECTOR.pack(1, *([0.0] * (DIM - 1)))))

    async def nearest(self, evidence: Evidence) -> str | None:
        seconds, micros = await self.redis.time()
        now = seconds * 1000 + micros // 1000
        query = (
            Query(f"(@family:{{{evidence.family}}} @expires:[({now} +inf])=>[KNN 1 @vector $q]")
            .no_content()
            .paging(0, 1)
            .timeout(max(1, int(self.cache.timeout * 1000)))
            .dialect(2)
        )
        result = await self.redis.ft(self.index).search(query, query_params={"q": evidence.vector})
        if result.warnings:
            raise ValueError("Incomplete search")
        if not result.docs:
            return None
        name = result.docs[0].id
        if not isinstance(name, str) or not re.fullmatch(
            re.escape(self.prefix) + "[0-9a-f]{64}", name
        ):
            raise ValueError("Invalid search document")
        return name[len(self.prefix) :]

    async def _embed(self, text: str, end: float) -> bytes:
        start = perf_counter()
        stamp = datetime.now(UTC)
        dispatched = False
        outcome = "cancelled"
        tokens = None
        try:
            async with asyncio.timeout(remaining(end)):
                dispatched = True
                vector = await self.embedder.embed(text)
                if isinstance(vector, EncodedVector):
                    tokens = vector.tokens
                unpack(vector)
                remaining(end)
                outcome = "success"
                return vector
        except EmbeddingBusy:
            outcome = "busy"
            raise
        except TimeoutError:
            outcome = "timeout"
            raise
        except Exception:
            outcome = "failure"
            raise
        finally:
            self.cache.metrics.embedding.labels(outcome).inc()
            with capture() as recorder:
                if dispatched and outcome != "busy" and recorder:
                    recorder.attempt(
                        "embedding", "local", VERSION, outcome, stamp, start, tokens, 0
                    )

    async def lookup(
        self, context: Context, key: CacheKey, deadline: float
    ) -> tuple[Generation | None, Evidence | None]:
        if (
            not APPROVED
            or context.identity.semantic_workload != WORKLOAD
            or not eligible_faq(context.request)
            or self.embedder.version != VERSION
        ):
            self.cache.metrics.semantic.labels("ineligible").inc()
            return None, None
        text = context.request.messages[0].content
        stage = "embedding"
        try:
            # Leave at least half the request for exact coordination and generation.
            start = perf_counter()
            end = start + remaining(deadline) / 2
            embed_end = min(end, start + self.timeout)
            with span("embedding"), self.cache.metrics.cache_duration.labels(stage).time():
                vector = await self._embed(text, embed_end)
            evidence = Evidence(context.family(key, self.embedder.version), text, vector)
            stage = "semantic_search"
            search_end = min(end, perf_counter() + self.cache.timeout)
            with span("semantic.search"), self.cache.metrics.cache_duration.labels(stage).time():
                async with asyncio.timeout(remaining(search_end)):
                    fingerprint = await self.nearest(evidence)
                    remaining(search_end)
                    if fingerprint is None or fingerprint == key.fingerprint:
                        self.cache.metrics.semantic.labels("no_candidate").inc()
                        self.cache.metrics.cache_events.labels("semantic_no_candidate").inc()
                        return None, evidence
                    hit = await self.fetch(context, key, evidence, fingerprint, search_end)
                    remaining(search_end)
                    if hit is None:
                        self.cache.metrics.cache_events.labels("semantic_candidate_miss").inc()
                    if hit is not None:
                        self.cache.metrics.semantic.labels("hit").inc()
                    return hit, evidence
        except TimeoutError:
            self.cache.metrics.cache_errors.labels(stage).inc()
            self.cache.metrics.cache_events.labels(f"{stage}_timeout").inc()
            return None, None
        except Exception:
            # Optional dependencies may raise backend-specific exceptions.
            # Never log text or swallow CancelledError.
            self.cache.metrics.cache_errors.labels(stage).inc()
            return None, None

    async def fetch(
        self, context: Context, key: CacheKey, evidence: Evidence, fingerprint: str, deadline: float
    ) -> Generation | None:
        reply = await self.cache._read(
            deadline,
            "semantic_fetch",
            "EVAL",
            FETCH,
            4,
            *key.epochs,
            self.prefix + fingerprint,
            f"cache:exact:v{FORMAT}:{fingerprint}",
            *key.generations,
            evidence.family,
            key.ttl_ms,
            VECTOR.size,
            self.cache.limit,
        )
        if not isinstance(reply, list) or len(reply) != 6:
            return None
        now, raw, vector, checksum, value, expires = reply
        if (
            type(now) is not int
            or type(expires) is not int
            or not isinstance(raw, bytes)
            or not isinstance(vector, bytes)
            or not isinstance(value, bytes)
            or vector_checksum(evidence.family, fingerprint, vector).encode() != checksum
        ):
            return None
        seed = raw.decode()
        score = cosine(evidence.vector, vector)
        if not accept(seed, evidence.text, score, THRESHOLD):
            self.cache.metrics.semantic.labels("similarity" if score < THRESHOLD else "guard").inc()
            self.cache.metrics.cache_events.labels("semantic_rejected").inc()
            return None
        original = context.key_for(seed, key)
        if original.fingerprint != fingerprint:
            return None
        return decode(original, value, now, expires=expires)

    async def publish(self, key: CacheKey, token: str, evidence: Evidence, deadline: float) -> None:
        try:
            async with asyncio.timeout(min(self.cache.timeout, remaining(deadline) / 2)):
                stored = await self.cache._command(
                    deadline,
                    "semantic_store",
                    "EVAL",
                    STORE,
                    5,
                    *key.epochs,
                    self.prefix + key.fingerprint,
                    key.entry,
                    key.lease,
                    *key.generations,
                    token,
                    evidence.family,
                    evidence.text,
                    evidence.vector,
                    vector_checksum(evidence.family, key.fingerprint, evidence.vector),
                )
            if stored == 1:
                self.cache.metrics.cache_events.labels("semantic_stored").inc()
            else:
                self.cache.metrics.cache_events.labels("semantic_store_skipped").inc()
        except Exception:
            self.cache.metrics.cache_events.labels("semantic_write_failed").inc()
