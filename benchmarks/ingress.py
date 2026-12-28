"""Test only inside the disposable verification overlay. See the reliability report."""

import asyncio
import json
import os
import ssl
import sys
from collections import Counter
from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

import httpx
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import select, text, update

from app.core.config import Settings
from app.core.lifespan import Resources, open_resources
from app.db.identity import Authenticator
from app.db.models import TenantPolicy, UsageRequest
from app.db.provision import provision
from benchmarks.measure import accounting, metrics
from benchmarks.trace import payload, trace

WORKERS = ["http://gateway:8000", "http://peer:8000"]
CHAT = "/v1/chat/completions"
USAGE = "/v1/usage?limit=100"
MARKER = "cr63-private-fixture"


async def tenant(db: Resources) -> tuple[UUID, str]:
    token = await provision(
        Settings(), "edge-" + uuid4().hex, False, exact_ttl_seconds=600, admin=True
    )
    identity = await Authenticator(db.sessions).authenticate(token)
    async with db.sessions.begin() as session:
        await session.execute(
            update(TenantPolicy)
            .where(TenantPolicy.tenant_id == identity.tenant_id)
            .values(tenant_rpm=60000, key_rpm=60000, tenant_burst=1000, key_burst=1000)
        )
    return identity.tenant_id, token


def headers(token: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token, "X-Cache-Mode": "exact"}


async def totals() -> list[Counter[str]]:
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + os.environ["METRICS_TOKEN"]}, trust_env=False
    ) as client:
        return await asyncio.gather(*(metrics(client, host) for host in WORKERS))


async def committed(db: Resources, scope: UUID, expected: int) -> None:
    async with asyncio.timeout(6):
        for _ in range(50):
            async with db.sessions() as session:
                ids = list(
                    await session.scalars(
                        select(UsageRequest.request_id).where(UsageRequest.tenant_id == scope)
                    )
                )
            if len(ids) == expected:
                return
            await asyncio.sleep(0.1)
        raise AssertionError((len(ids), expected))


async def routes(db: Resources, client: httpx.AsyncClient) -> None:
    for path in (
        "/metrics",
        "/openapi.json",
        "/v1/usage?limit=99",
        "/v1/models?x=1",
        "/api/health",
        "/v1/traces",
        "/prometheus",
        "/grafana",
    ):
        assert (await client.get(path)).status_code == 404
    assert (await client.post("/v1/cache/invalidate")).status_code == 404
    for url in WORKERS:
        assert (await client.get(url + "/metrics")).status_code == 403
    for path in (USAGE, "/v1/models"):
        assert (await client.get(path)).status_code == 401
    assert (await client.post(CHAT, json=payload(MARKER))).status_code == 401
    accounts = [await tenant(db) for _ in range(2)]
    ids: list[set[str]] = []
    for scope, key in accounts:
        own = set()
        for outcome in ("MISS", "EXACT_HIT"):
            response = await client.post(CHAT, headers=headers(key), json=payload(MARKER))
            assert response.status_code == 200 and response.headers["x-cache-status"] == outcome
            own.add(response.headers["x-request-id"])
        assert len(own) == 2
        ids.append(own)
        await committed(db, scope, 2)
    assert ids[0].isdisjoint(ids[1])
    for (_, key), own in zip(accounts, ids, strict=True):
        response = await client.get(USAGE, headers={"Authorization": "Bearer " + key})
        page = response.raise_for_status().json()
        assert {UUID(r["request_id"]).hex for r in page["requests"]} == own
        assert page["generation"]["count"] == 1
    print("Private routes, authentication and two independent tenant histories passed")


async def burst(db: Resources, client: httpx.AsyncClient) -> None:
    scope, key = await tenant(db)
    before = await totals()
    barrier = asyncio.Barrier(100)

    async def post() -> httpx.Response:
        await barrier.wait()
        return await client.post(CHAT, headers=headers(key), json=payload(MARKER))

    start = datetime.now(UTC)
    replies = await asyncio.gather(*(post() for _ in range(100)))
    await committed(db, scope, 100)
    after = await totals()
    delta = [a - b for a, b in zip(after, before, strict=True)]
    status = Counter(r.status_code for r in replies)
    cache = Counter(r.headers.get("x-cache-status") for r in replies)
    usage = await accounting(db, scope, start)
    calls = [d["provider_calls_total"] for d in delta]
    n = [d["requests_total"] for d in delta]
    print(
        json.dumps(
            dict(
                utc=start.isoformat(),
                status=status,
                cache=cache,
                calls=calls,
                replicas=n,
                usage=usage,
            ),
            default=str,
        ),
        flush=True,
    )
    assert status == {200: 100} and sum(n) == 100 and min(n) > 0
    assert len({r.headers["x-request-id"] for r in replies}) == 100
    assert len({json.dumps(r.json()["choices"]) for r in replies}) == 1
    assert sum(calls) == cache["MISS"] == 1
    assert cache["EXACT_HIT"] + cache["COALESCED"] == 99
    assert usage["requests"]["n"] == 100
    (attempt,) = usage["attempts"]
    assert attempt["kind"] == "generation" and attempt["n"] == 1
    assert sum(d["accounting_persisted_total"] for d in delta) == 100
    assert not any(d["accounting_dropped_total"] for d in delta)


async def pressure(db: Resources, client: httpx.AsyncClient, shutdown: bool) -> None:
    # Hold only the accounting table in this disposable database. Auth still runs.
    scope, key = await tenant(db)
    host = WORKERS[int(shutdown)]
    url = host + CHAT

    async def send() -> str:
        r = await client.post(url, headers=headers(key), json=payload(MARKER))
        return r.raise_for_status().headers["x-cache-status"]

    assert await send() == "MISS"
    await committed(db, scope, 1)
    before = (await totals())[int(shutdown)]
    async with db.engine.begin() as conn:
        await conn.execute(text("LOCK TABLE usage_requests IN ACCESS EXCLUSIVE MODE"))
        start = perf_counter()
        assert await send() == "EXACT_HIT"
        if shutdown:
            # The controlling process stops peer on this signal. Release the
            # lock within the writer's retry and graceful shutdown budgets.
            print("PENDING", flush=True)
            await asyncio.sleep(1.5)
        else:
            assert await asyncio.gather(*(send() for _ in range(16))) == ["EXACT_HIT"] * 16
            peak = (await totals())[0]
            assert peak["accounting_queue_depth"] == 4
            assert peak["accounting_dropped_total"] - before["accounting_dropped_total"] == 12
        held = perf_counter() - start
    if shutdown:
        await committed(db, scope, 2)
        print("Pending event committed", round(held, 3))
        return
    await committed(db, scope, 6)
    assert await send() == "EXACT_HIT"
    await committed(db, scope, 7)
    delta = (await totals())[0] - before
    assert delta["accounting_dropped_total"] == 12
    assert delta["accounting_persisted_total"] == 6
    assert delta["provider_calls_total"] == 0
    r = await client.get(
        host + "/metrics", headers={"Authorization": "Bearer " + os.environ["METRICS_TOKEN"]}
    )
    assert any(
        s.name == "cacherelay_accounting_dropped_total"
        and s.labels["reason"] == "full"
        and s.value >= 12
        for family in text_string_to_metric_families(r.text)
        for s in family.samples
    )
    print("18 hits, 12 full drops, 6 persisted including recovery", round(held, 3))


async def main(mode: str) -> None:
    if not __debug__ or os.getenv("CACHERELAY_TEST_ISOLATED") != "1":
        raise SystemExit("Run in the isolated verification overlay with assertions enabled")
    config = Settings()
    assert config.redis_url.get_secret_value() == "redis://redis:6379/0"
    assert config.database_url.get_secret_value().endswith("@postgres:5432/cacherelay")
    assert not (config.model_routes or config.ollama_model or config.cacherelay_openai_api_key)
    async with (
        asyncio.timeout(60),
        open_resources(config) as db,
        httpx.AsyncClient(
            base_url="https://edge",
            verify=ssl.create_default_context(cafile="/edge.crt"),
            trust_env=False,
            timeout=15,
        ) as client,
    ):
        if mode == "routes":
            await routes(db, client)
        elif mode == "burst":
            await burst(db, client)
        elif mode in ("pressure", "shutdown"):
            assert config.usage_queue_size == 4
            await pressure(db, client, mode == "shutdown")
        elif mode == "prepare":
            scope, key = await tenant(db)
            seeds, _ = trace("exact", True)
            for seed in seeds:
                r = await client.post(CHAT, headers=headers(key), json=payload(seed))
                assert r.raise_for_status().headers["x-cache-status"] == "MISS"
            await committed(db, scope, len(seeds))
            # Credentials go only to the parent runner's private stdout pipe.
            print(
                json.dumps(
                    dict(
                        key=key,
                        scope=str(scope),
                        counters=await totals(),
                        start=datetime.now(UTC).isoformat(),
                    )
                )
            )
        elif mode == "finish":
            state: dict[str, Any] = json.load(sys.stdin)
            scope = UUID(state["scope"])
            usage = await accounting(db, scope, datetime.fromisoformat(state["start"]))
            delta = [a - Counter(b) for a, b in zip(await totals(), state["counters"], strict=True)]
            print(json.dumps(dict(usage=usage, replicas=delta), default=str))
        else:
            raise ValueError("Unknown mode")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
