"""Opt-in, isolated Docker pressure and crash probes. Never reconfigure an existing Redis."""

import asyncio
import os
import re
import subprocess
import sys
from dataclasses import replace
from time import perf_counter
from uuid import UUID, uuid4

from pydantic import SecretStr
from redis.exceptions import OutOfMemoryError, RedisError

from app.api.schemas import ChatRequest
from app.cache.exact import CacheUnavailable, ExactCache, GenerationChanged
from app.cache.faq import WORKLOAD
from app.cache.identity import cache_key
from app.cache.semantic import Context, Evidence, SemanticCache
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import Recheck, SingleFlight
from app.core.errors import GatewayError
from app.db.identity import Identity
from app.db.redis import create_redis
from app.embeddings import DIM, VECTOR, VERSION
from app.providers.base import Generation
from app.providers.fake import FakeProvider
from app.telemetry import Metrics
from benchmarks.server import settings
from benchmarks.trace import payload

IMAGE = "redis:8@sha256:e490f9a6ba3361161b216cfd6f2fc4126c6e41d63b4c3611fb36dd3f14757030"


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True, timeout=45).strip()


async def crash_owner() -> None:
    # Parent passes the random probe port and two fresh IDs on stdin.
    port, tenant, key = sys.stdin.readline().split()
    cache, identity, body, provider = fixture(int(port), UUID(tenant), UUID(key))
    cache.lease_ms = 2000

    async def crash(deadline: float, check: Recheck | None) -> Generation:
        os._exit(42)

    await SingleFlight(cache, 1).run(identity, body, provider, perf_counter() + 10, crash)


def fixture(
    port: int, tenant: UUID, key: UUID
) -> tuple[ExactCache, Identity, ChatRequest, FakeProvider]:
    config = settings("C", 0).model_copy(
        update={
            "redis_url": SecretStr(f"redis://127.0.0.1:{port}/0"),
            "redis_socket_timeout_seconds": 0.3,
        }
    )
    return (
        ExactCache(create_redis(config), config, Metrics()),
        Identity(tenant, key, "admin", frozenset({"fake-chat"}), 1, 60, 10, 60, 10, 60),
        ChatRequest.model_validate(payload("Crash experiment")),
        FakeProvider(),
    )


async def probe(container: str, port: int) -> None:
    cache, identity, body, provider = fixture(port, uuid4(), uuid4())
    redis = cache.redis
    limiter = RateLimiter(redis)
    try:
        # Docker can publish a port while the server is still loading modules.
        async with asyncio.timeout(15):
            while True:
                try:
                    if await redis.ping():
                        break
                except (RedisError, OSError):
                    pass
                await asyncio.sleep(0.2)
        await limiter.admit(identity)
        epochs = await cache.snapshot(identity.tenant_id, body.model, perf_counter() + 2)
        key = cache_key(identity, body, provider, 1, epochs)
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "benchmarks.faults", "child", stdin=asyncio.subprocess.PIPE
        )
        try:
            async with asyncio.timeout(30):
                await proc.communicate(f"{port} {identity.tenant_id} {identity.key_id}\n".encode())
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        assert proc.returncode == 42 and await redis.pttl(key.lease) > 0

        async def generate(deadline: float, check: Recheck | None) -> Generation:
            return await provider.complete(body)

        results = await asyncio.gather(
            *(
                SingleFlight(cache, 1).run(identity, body, provider, perf_counter() + 6, generate)
                for _ in range(6)
            )
        )
        assert provider.calls == 1 and sum(status == "MISS" for _, status in results) == 1
        print("Crash after election, six followers, one replacement generation")
        assert await cache.acquire(key, "pressure-probe", perf_counter() + 2)
        # Address only the container just created, even for fault configuration.
        await asyncio.to_thread(
            docker, "exec", container, "redis-cli", "CONFIG", "SET", "maxmemory", "1"
        )
        try:
            try:
                await redis.set("pressure", "x", ex=10)
            except OutOfMemoryError:
                pass
            else:
                raise AssertionError("Expected Redis OOM")
            try:
                await cache.publish(key, "pressure-probe", results[0][0], perf_counter() + 2)
            except CacheUnavailable:
                pass
            else:
                raise AssertionError("Expected rejected cache publication")
            await denied(limiter, identity)
        finally:
            await asyncio.to_thread(
                docker, "exec", container, "redis-cli", "CONFIG", "SET", "maxmemory", "32mb"
            )
        await cache.release(key, "pressure-probe", perf_counter() + 2)
        await limiter.admit(identity)
        assert (await cache.lookup(key, perf_counter() + 2))[0] is not None
        print("Noeviction OOM, admission 503, recovered with cached value")
        await asyncio.to_thread(docker, "pause", container)
        try:
            await denied(limiter, identity)
        finally:
            await asyncio.to_thread(docker, "unpause", container)
        await limiter.admit(identity)
        print("Paused Redis, bounded 503, admission recovered")
    finally:
        await redis.aclose()


async def denied(limiter: RateLimiter, identity: Identity) -> None:
    try:
        async with asyncio.timeout(2):
            await limiter.admit(identity)
    except GatewayError as error:
        assert error.status == 503 and error.code == "limiter_unavailable"
    else:
        raise AssertionError("Admission failed open")


class ConstantEmbedding:
    version = VERSION

    async def embed(self, text: str) -> bytes:
        return VECTOR.pack(1, *([0.0] * (DIM - 1)))


async def snapshot_recovery(container: str, port: int) -> None:
    """Load a pre-invalidation RDB into a second Redis process in our container."""
    tenant, actor = uuid4(), uuid4()
    first, identity, _, provider = fixture(port, tenant, actor)
    identity = replace(identity, semantic_workload=WORKLOAD)
    alternate = docker("port", container, "6380/tcp")
    assert re.fullmatch(r"127\.0\.0\.1:\d+", alternate)
    restored, _, _, _ = fixture(int(alternate.split(":")[1]), tenant, actor)
    seed = ChatRequest.model_validate(payload("How do I export a report?"))
    query = ChatRequest.model_validate(payload("What are the steps to export a report?"))
    model = ConstantEmbedding()

    async def send(flight: SingleFlight, request: ChatRequest) -> str:
        result = await flight.run(
            identity,
            request,
            provider,
            perf_counter() + 4,
            lambda deadline, check: provider.complete(request),
            semantic=True,
        )
        return result[1]

    try:
        index = SemanticCache(first, model, 1)
        await index.initialize()
        flight = SingleFlight(first, 1, index)
        assert await send(flight, seed) == "MISS"
        assert await send(flight, query) == "SEMANTIC_HIT"
        old = await first.snapshot(tenant, seed.model, perf_counter() + 2)
        key = cache_key(identity, seed, provider, 1, old)
        assert await first.redis.save()
        await first.invalidate(tenant, seed.model, perf_counter() + 2)
        assert await send(flight, seed) == "MISS"
        await asyncio.to_thread(
            docker,
            "exec",
            "-d",
            container,
            "redis-server",
            "--loadmodule",
            "/usr/local/lib/redis/modules/redisearch.so",
            "--port",
            "6380",
            "--dir",
            "/data",
            "--save",
            "",
            "--maxmemory",
            "32mb",
            "--maxmemory-policy",
            "noeviction",
        )
        async with asyncio.timeout(15):
            while True:
                try:
                    if await restored.redis.ping():
                        break
                except (RedisError, OSError):
                    pass
                await asyncio.sleep(0.1)
        assert await restored.redis.exists(key.entry, index.prefix + key.fingerprint) == 2
        assert await restored.redis.get(key.epochs[1]) == old[1].encode()
        fresh = await restored.snapshot(tenant, seed.model, perf_counter() + 2)
        assert old[0][40:] == fresh[0][40:] and old[0][:40] != fresh[0][:40]
        try:
            await restored.lookup(key, perf_counter() + 2)
        except GenerationChanged:
            pass
        else:
            raise AssertionError("Accepted a pre-restart exact snapshot")
        recovered = SemanticCache(restored, model, 1)
        await recovered.initialize()
        context = Context(identity, query, provider, 1)
        query_key = cache_key(identity, query, provider, 1, old)
        evidence = Evidence(
            context.family(query_key, VERSION),
            query.messages[0].content,
            await model.embed(query.messages[0].content),
        )
        assert (
            await recovered.fetch(context, query_key, evidence, key.fingerprint, perf_counter() + 2)
            is None
        )
        flight = SingleFlight(restored, 1, recovered)
        assert await send(flight, seed) == "MISS"
        assert await send(flight, seed) == "EXACT_HIT"
        assert await send(flight, query) == "SEMANTIC_HIT"
        print("Restored RDB rejects stale exact and semantic records, fresh reuse recovered")
    finally:
        await first.redis.aclose()
        await restored.redis.aclose()


def main() -> None:
    if not __debug__:
        raise RuntimeError("Fault checks require assertions")
    container = docker(
        "run",
        "--rm",
        "-d",
        "--memory",
        "128m",
        "-p",
        "127.0.0.1::6379",
        "-p",
        "127.0.0.1::6380",
        "--tmpfs",
        "/data",
        IMAGE,
        "redis-server",
        "--maxmemory",
        "32mb",
        "--maxmemory-policy",
        "noeviction",
    )
    if not re.fullmatch("[0-9a-f]{64}", container):
        raise ValueError("Invalid container ID")
    try:
        address = docker("port", container, "6379/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
            raise ValueError("Expected loopback mapping")
        port = int(address.split(":")[1])
        asyncio.run(probe(container, port))
        asyncio.run(snapshot_recovery(container, port))
    finally:
        docker("stop", "-t", "3", container)


if __name__ == "__main__":
    if sys.argv[1:] == ["child"]:
        asyncio.run(crash_owner())
    else:
        main()
