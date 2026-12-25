"""Bounded snapshots. Only aggregate counters and timings leave the test stack."""

import asyncio
from collections import Counter
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx
from prometheus_client.parser import text_string_to_metric_families
from redis.exceptions import ResponseError
from sqlalchemy import text

from app.cache.semantic import INDEX
from app.core.lifespan import Resources


async def metrics(client: httpx.AsyncClient, url: str) -> Counter[str]:
    response = await client.get(url + "/metrics")
    response.raise_for_status()
    data: Counter[str] = Counter()
    for family in text_string_to_metric_families(response.text):
        for sample in family.samples:
            name = sample.name.removeprefix("cacherelay_")
            if name.endswith(
                ("_total", "_count", "_sum", "queue_depth", "connections", "inflight")
            ):
                if name.startswith(
                    ("cache_duration", "embeddings", "cache_errors", "semantic_", "cache_events")
                ):
                    name += "." + ".".join(sample.labels.values())
                data[name] += sample.value  # type: ignore[assignment]
    return data


async def snapshot(client: httpx.AsyncClient, urls: list[str]) -> list[Counter[str]]:
    return list(await asyncio.gather(*(metrics(client, url) for url in urls)))


async def drained(client: httpx.AsyncClient, urls: list[str]) -> list[Counter[str]]:
    # Authentication failures and capacity rejections have no usage event.
    # Allow one in-progress writer to finish after queue depth reaches zero.
    empty = 0
    for _ in range(150):
        values = await snapshot(client, urls)
        if all(not m["accounting_queue_depth"] for m in values):
            empty += 1
            if empty >= 21 or all(
                m["accounting_persisted_total"] + m["accounting_dropped_total"]
                >= m["requests_total"]
                for m in values
            ):
                return values
        else:
            empty = 0
        await asyncio.sleep(0.2)
    raise RuntimeError("Accounting did not drain")


async def resources_state(db: Resources) -> dict[str, Any]:
    info = await db.redis.info()
    state = {
        k: info[k]
        for k in (
            "used_memory",
            "used_memory_rss",
            "maxmemory",
            "total_commands_processed",
            "evicted_keys",
            "connected_clients",
            "used_cpu_sys",
            "used_cpu_user",
            "redis_version",
        )
    }
    try:
        index = await db.redis.ft(INDEX).info()  # type: ignore[no-untyped-call]
        state["vector_mb"] = index["vector_index_sz_mb"]
    except ResponseError:
        state["vector_mb"] = None
    return state


async def sample(
    db: Resources, client: httpx.AsyncClient, urls: list[str], processes: list[Any]
) -> dict[str, Any]:
    values = await snapshot(client, urls)
    async with db.engine.connect() as conn:
        pg = (
            await conn.execute(
                text("""
            select count(*) connections, count(*) filter(where state='active') active,
                count(*) filter(where wait_event_type='Lock') waiting
            from pg_stat_activity where datname=current_database() and pid<>pg_backend_pid()
        """)
            )
        ).one()
    return dict(
        pg=pg._asdict(),
        rss=[p.memory_info().rss for p in processes],
        cpu_s=[sum(p.cpu_times()[:2]) for p in processes],
        queue=[v["accounting_queue_depth"] for v in values],
        pool=[v["bench_auth_connections"] for v in values],
        inflight=[v["inflight"] for v in values],
    )


async def accounting(db: Resources, tenant: UUID, start: datetime) -> dict[str, Any]:
    where = " where tenant_id=:tenant and r.created_at>=:start"
    args = dict(tenant=tenant, start=start)
    async with db.engine.connect() as conn:
        requests = (
            await conn.execute(
                text(
                    """
            select count(*) n,percentile_cont(array[0.5,0.95,0.99])
            within group(order by latency_ms) gateway_ms from usage_requests r
            """
                    + where
                ),
                args,
            )
        ).one()
        attempts = await conn.execute(
            text(
                """
            select kind,a.status,count(*) n,
                case when count(tokens_in)=count(*) then sum(tokens_in) end inputs,
                case when count(tokens_out)=count(*) then sum(tokens_out) end outputs,
                sum(estimated_usd) known_usd,count(*)-count(estimated_usd) unknown,
                percentile_cont(array[0.5,0.95,0.99])
                within group(order by a.latency_ms) ms
            from usage_requests r join usage_attempts a using(request_id)
            """
                + where
                + " group by kind,a.status order by kind,a.status"
            ),
            args,
        )
        # Sweep half-open attempt intervals. Probe only committed rows from this scope.
        overlap = await conn.scalar(
            text("""
                with calls as (
                    select a.started_at t, a.latency_ms * interval '1 ms' duration
                    from usage_requests r join usage_attempts a using(request_id)
                    where r.tenant_id=:tenant and r.created_at>=:start and kind='generation'
                ), changes as (
                    select t,1 delta from calls union all select t+duration,-1 from calls
                )
                select coalesce(max(active),0) from (
                    select sum(delta) over(order by t) active from changes
                ) counts
            """),
            args,
        )
        return dict(
            requests=requests._asdict(),
            attempts=[r._asdict() for r in attempts],
            generation_overlap=overlap,
        )
