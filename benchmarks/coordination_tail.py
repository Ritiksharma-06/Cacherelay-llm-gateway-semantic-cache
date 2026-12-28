"""Run python -m benchmarks.coordination_tail against disposable, migrated test stores."""

import asyncio
import json
import multiprocessing as mp
import os
import socket
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.retry import Retry
from sqlalchemy import delete, func, select, update

from app.cache.exact import PUBLISH, RELEASE
from app.core.config import Settings
from app.core.lifespan import Resources, open_resources
from app.db.identity import Authenticator
from app.db.models import Tenant, TenantPolicy, UsageAttempt, UsageRequest
from app.db.provision import provision
from app.main import create_app
from benchmarks.coordination_probe import Burst, histogram, summary
from benchmarks.server import settings

CONDITIONS = (
    "restart",
    "warm",
    "reconnect",
    "contention",
    "recovered",
    "publish_before",
    "publish_after",
    "release_before",
    "release_after",
    "both_after",
    "both_before",
    "tcp_cut",
    "owner_exit",
)
OUTPUT = Path("benchmarks/results/local/coordination_acceptance.jsonl")
BODY = {
    "model": "fake-chat",
    "temperature": 0,
    "messages": [{"role": "user", "content": "same prompt"}],
}


class Connection(Protocol):
    def poll(self, timeout: float, /) -> bool: ...
    def recv(self) -> Any: ...
    def send(self, value: Any, /) -> None: ...
    def close(self) -> None: ...


def config() -> Settings:
    return settings("C", 800).model_copy(
        update={
            "request_timeout_seconds": 10,
            "provider_timeout_seconds": 5,
            "max_inflight_requests": 64,
            "provider_concurrency": 8,
        }
    )


async def observe_trial(
    pipe: Connection, condition: str, resources: Resources, provider: Any, probe: Burst
) -> None:
    redis = resources.redis
    dispatch: Callable[..., Awaitable[Any]] = redis.execute_command
    target, _, timing = condition.partition("_")
    keys: tuple[str, str] | None = None
    publisher: str | None = None
    injected: set[str] = set()

    async def interrupt(args: tuple[Any, ...]) -> None:
        # Suppress the next acknowledgement on a dedicated pool socket.
        # Once a different connection sees the entry, make Redis close
        # only this socket while redis-py is waiting for the EVAL reply.
        async with redis.client() as wire:
            client_id = await wire.client_id()
            connection: Any = wire.connection
            try:
                await connection.send_command("CLIENT", "REPLY", "SKIP")
                pending = asyncio.create_task(wire.execute_command(*args))  # type: ignore[no-untyped-call]
                try:
                    async with asyncio.timeout(0.08):
                        while not await dispatch("EXISTS", args[5]):
                            if pending.done():
                                raise RuntimeError("Publication finished before disconnect")
                        probe.counts["publish_applied"] += 1
                        probe.counts["killed"] += await dispatch("CLIENT", "KILL", "ID", client_id)
                        await pending
                except RedisConnectionError:
                    probe.counts["lost_socket"] += 1
                    raise
                finally:
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
            finally:
                await connection.disconnect()

    async def execute(*args: Any, **kwargs: Any) -> Any:
        nonlocal keys, publisher
        if args[:2] == ("EVAL", PUBLISH):
            op = "publish"
            keys = (args[5], args[6])
            publisher = args[9]
        elif args[:2] == ("EVAL", RELEASE):
            # A leader can release without generating, e.g. after a failed
            # owner recheck. Inject only on the publishing token's cleanup.
            if args[4] != publisher:
                probe.counts["other_cleanup"] += 1
                reply = await dispatch(*args, **kwargs)
                probe.counts["other_cleanup_applied"] += int(reply == 1)
                return reply
            op = "release"
        else:
            return await dispatch(*args, **kwargs)
        if op == "publish" and condition == "owner_exit":
            # The fake completed, but no publication or accounting was sent.
            pipe.send((provider.calls - before, keys))
            os._exit(73)
        if op == "publish" and condition == "tcp_cut":
            await interrupt(args)
            raise RuntimeError("Expected a broken connection")
        inject = target in (op, "both") and op not in injected
        if inject and condition == "publish_before":
            # The replacement can be on either replica. Inject exactly once
            # across the pair, using a separate expiring test marker.
            inject = bool(await dispatch("SET", "probe:" + args[5], "1", "NX", "EX", 60))
        if inject:
            injected.add(op)
            probe.counts[op + "_" + timing] += 1
            if timing == "before":
                await asyncio.sleep(0.25)
        reply = await dispatch(*args, **kwargs)
        if reply == (b"stored" if op == "publish" else 1):
            probe.counts[op + "_applied"] += 1
        if inject and timing == "after":
            await asyncio.sleep(0.25)
        return reply

    async with AsyncExitStack() as stack:
        if condition == "reconnect":
            await redis.connection_pool.disconnect()
        if condition == "contention":
            for _ in range(15):
                await stack.enter_async_context(redis.client())
        patch = stack.enter_context(pytest.MonkeyPatch.context())
        patch.setattr(redis, "execute_command", execute)
        before = provider.calls
        probe.samples.clear()
        probe.counts.clear()
        probe.stop.clear()
        probe.checkout_started = False
        probe.started = "active"
        probe.start = perf_counter()
        probe.timer = asyncio.get_running_loop().call_later(0.02, probe.tick, probe.start + 0.02)
        pipe.send("ready")
        try:
            if await asyncio.to_thread(pipe.recv) != "finish":
                raise RuntimeError("Unexpected trial boundary")
        finally:
            probe.finish()
    state = {}
    if keys:
        state = {"entry_ms": await redis.pttl(keys[0]), "lease_ms": await redis.pttl(keys[1])}
    await asyncio.to_thread(
        pipe.send, (provider.calls - before, probe.counts, probe.samples, state)
    )


async def serve(pipe: Connection) -> None:
    app = create_app(config())
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="critical"))
    probe = Burst()
    probe.stall = False
    with socket.socket() as sock, pytest.MonkeyPatch.context() as patch:
        sock.bind(("127.0.0.1", 0))
        probe.install(patch)
        pipe.send("loaded")
        if await asyncio.to_thread(pipe.recv) != "start":
            return
        start = perf_counter()
        async with asyncio.TaskGroup() as tasks:
            task = tasks.create_task(server.serve(sockets=[sock]))
            while not server.started:
                if task.done():
                    raise RuntimeError("Gateway startup failed")
                await asyncio.sleep(0.005)
            pipe.send((sock.getsockname()[1], round(1000 * (perf_counter() - start), 3)))
            gateway = app.state.gateway
            while (condition := await asyncio.to_thread(pipe.recv)) != "stop":
                await observe_trial(
                    pipe, condition, app.state.resources, gateway.providers["fake-chat"], probe
                )
                await asyncio.wait_for(gateway.writer.queue.join(), timeout=5)
                pipe.send("drained")
            server.should_exit = True


def worker(pipe: Connection) -> None:
    asyncio.run(serve(pipe))


@contextmanager
def replicas() -> Iterator[list[Connection]]:
    context = mp.get_context("spawn")
    workers = []
    pipes: list[Connection] = []
    try:
        for _ in range(2):
            parent, child = context.Pipe()
            process = context.Process(target=worker, args=(child,))
            process.start()
            child.close()
            workers.append(process)
            pipes.append(parent)
        yield pipes
    finally:
        for pipe in pipes:
            try:
                pipe.send("stop")
            except OSError:
                pass
            pipe.close()
        for process in workers:
            process.join(8)
            if process.is_alive():
                process.terminate()
                process.join(3)


def receive(pipes: list[Connection]) -> list[Any]:
    replies = []
    for pipe in pipes:
        if not pipe.poll(30):
            raise TimeoutError("Gateway control timeout")
        replies.append(pipe.recv())
    return replies


def signal(pipes: list[Connection], command: str) -> list[Any]:
    for pipe in pipes:
        pipe.send(command)
    return receive(pipes)


async def submit(client: httpx.AsyncClient, port: int, token: str) -> httpx.Response:
    return await client.post(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        headers={"Authorization": "Bearer " + token, "X-Cache-Mode": "exact"},
        json=BODY,
    )


async def load(ports: list[int], token: str, row: dict[str, Any]) -> None:
    barrier = asyncio.Barrier(100)
    latencies: list[float] = []
    starts: list[float] = []
    outcomes: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    ids: set[str] = set()
    answers: set[str] = set()
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:

        async def post(port: int) -> None:
            await barrier.wait()
            start = perf_counter()
            starts.append(start)
            try:
                response = await submit(client, port, token)
            except httpx.TransportError:
                outcomes["transport"] += 1
                return
            finally:
                latencies.append(perf_counter() - start)
            ids.add(response.headers["x-request-id"])
            if response.status_code == 200:
                answers.add(json.dumps(response.json()["choices"], sort_keys=True))
                outcomes["ok"] += 1
                statuses[response.headers["x-cache-status"]] += 1
            else:
                code = response.json()["error"]["code"]
                expected = {"timeout": 504, "coordination_busy": 503}
                outcomes[code if expected.get(code) == response.status_code else "other"] += 1

        async with asyncio.timeout(22):
            await asyncio.gather(*(post(port) for _ in range(50) for port in ports))
    row["http"] = dict(outcomes, sent=len(starts))
    row["distinct_ids"] = len(ids)
    row["distinct_answers"] = len(answers)
    row["cache"] = statuses
    row["http_ms"] = summary([1000 * t for t in latencies])
    row["dispatch_spread_ms"] = round(1000 * (max(starts) - min(starts)), 3)


def save(row: dict[str, Any]) -> None:
    with OUTPUT.open("a", encoding="utf-8") as stream:
        print(json.dumps(row, separators=(",", ":")), file=stream)


async def accounting(db: Resources, tenant: UUID, row: dict[str, Any]) -> None:
    async with db.sessions() as session:
        requests = select(UsageRequest.request_id).where(UsageRequest.tenant_id == tenant)
        row["db_requests"] = await session.scalar(
            select(func.count()).select_from(requests.subquery())
        )
        row["db_calls"] = await session.scalar(
            select(func.count())
            .select_from(UsageAttempt)
            .where(UsageAttempt.request_id.in_(requests), UsageAttempt.kind == "generation")
        )
        statuses = await session.scalars(
            select(UsageRequest.status).where(UsageRequest.tenant_id == tenant)
        )
        row["db_status"] = Counter(map(str, statuses))


def verify(row: dict[str, Any]) -> None:
    condition = row["condition"]
    counts = row["counts"]
    crash = condition == "owner_exit"
    blocked = condition == "both_before"
    duplicate = condition == "publish_before"
    calls = 2 if duplicate else 1
    assert sum(row["calls"]) == calls
    assert row["db_calls"] == (0 if crash else calls)
    assert row["db_requests"] == row["distinct_ids"] == (50 if crash else 100)
    assert row["distinct_answers"] == (0 if crash else 1)
    assert row["http_ms"][0] == 100 and row["http_ms"][-1] < 15000
    assert not counts.get("overflow")
    if crash:
        assert row["http"] == {"sent": 100, "transport": 50, "timeout": 50}
        assert row["db_status"] == {"504": 50} and not row["cache"]
    elif blocked:
        assert row["http"] == {"sent": 100, "ok": 1, "timeout": 99}
        assert row["db_status"] == {"200": 1, "504": 99} and row["cache"] == {"MISS": 1}
    else:
        assert row["http"] == {"sent": 100, "ok": 100} and row["db_status"] == {"200": 100}
        cache = row["cache"]
        assert cache["MISS"] == calls
        assert cache.get("COALESCED", 0) + cache.get("EXACT_HIT", 0) == 100 - calls
    target, _, timing = condition.partition("_")
    for op in ("publish", "release"):
        if target in (op, "both"):
            assert counts[f"{op}_{timing}"] == counts[f"{op}_failed"] == 1
    if condition == "tcp_cut":
        assert counts["killed"] == counts["lost_socket"] == counts["publish_failed"] == 1
    if condition == "contention":
        assert counts["pool_full"] > 0
    if condition == "reconnect":
        assert row["ms"]["connect"][0] > 0
    missing = crash or blocked
    orphan = missing or condition == "release_before"
    assert counts.get("publish_applied", 0) == int(not missing)
    assert counts.get("release_applied", 0) == (0 if orphan else calls)
    assert row["state"]
    for state in row["state"]:
        assert state["entry_ms"] == -2 if missing else 0 < state["entry_ms"] <= 60000
        assert 0 < state["lease_ms"] <= 15000 if orphan else state["lease_ms"] == -2


async def recover(
    db: Resources, tenant: UUID, token: str, pipes: list[Connection], port: int, row: dict[str, Any]
) -> None:
    # Wait out the real TTL without deleting the lease, then replay on the
    # same tenant. Keep these calls separate from the synchronized sample.
    state = row["state"][0]
    if state["lease_ms"] > 0:
        await asyncio.sleep(state["lease_ms"] / 1000 + 0.1)
    missing = state["entry_ms"] == -2
    recovery: dict[str, Any] = {}
    row["recovery"] = recovery
    assert await asyncio.to_thread(signal, pipes, "replay") == ["ready"] * len(pipes)
    async with httpx.AsyncClient(timeout=12, trust_env=False) as client:
        responses = [await submit(client, port, token) for _ in range(2)]
    results = await asyncio.to_thread(signal, pipes, "finish")
    assert await asyncio.to_thread(receive, pipes) == ["drained"] * len(pipes)
    recovery["cache"] = [r.headers.get("x-cache-status") for r in responses]
    recovery["calls"] = sum(result[0] for result in results)
    recovery["state"] = [result[3] for result in results if result[3]]
    await accounting(db, tenant, recovery)
    assert all(r.status_code == 200 for r in responses)
    assert recovery["cache"] == ["MISS" if missing else "EXACT_HIT", "EXACT_HIT"]
    assert recovery["calls"] == int(missing)
    assert recovery["db_calls"] == row["db_calls"] + int(missing)
    assert recovery["db_requests"] == row["db_requests"] + 2
    if missing:
        (final,) = recovery["state"]
        assert final["entry_ms"] > 0 and final["lease_ms"] == -2


async def run_round(
    db: Resources, client: Redis, number: int, pipes: list[Connection], conditions: tuple[str, ...]
) -> None:
    if await asyncio.to_thread(receive, pipes) != ["loaded"] * 2:
        raise RuntimeError("Worker initialization failed")
    ready: list[Any] = []
    for condition in conditions:
        token = await provision(config(), "tail-" + uuid4().hex, False, exact_ttl_seconds=60)
        tenant = (await Authenticator(db.sessions).authenticate(token)).tenant_id
        row: dict[str, Any] = {"round": number, "condition": condition}
        try:
            async with db.sessions.begin() as session:
                await session.execute(
                    update(TenantPolicy)
                    .where(TenantPolicy.tenant_id == tenant)
                    .values(key_burst=150, tenant_burst=150)
                )
            if not ready:
                ready = await asyncio.to_thread(signal, pipes, "start")
                row["startup_ms"] = [t for _, t in ready]
            if condition == "warm":
                await asyncio.sleep(1)
            if await asyncio.to_thread(signal, pipes, condition) != ["ready"] * 2:
                raise RuntimeError("Trial setup failed")
            before = await asyncio.to_thread(histogram, client)
            row["utc"] = datetime.now(UTC).isoformat()
            await load([port for port, _ in ready], token, row)
            live = list(pipes)
            if condition == "owner_exit":
                (dead,) = [i for i, pipe in enumerate(pipes) if pipe.poll(0)]
                row["dead_worker"] = dead
                lost_calls, (entry, lease) = live.pop(dead).recv()
                orphan = {
                    "entry_ms": await db.redis.pttl(entry),
                    "lease_ms": await db.redis.pttl(lease),
                }
            results = await asyncio.to_thread(signal, live, "finish")
            row["eval_us"] = await asyncio.to_thread(histogram, client) - before
            samples: dict[str, list[float]] = defaultdict(list)
            counts: Counter[str] = Counter()
            row["calls"] = [calls for calls, *_ in results]
            row["state"] = [state for *_, state in results if state]
            if condition == "owner_exit":
                row["calls"].insert(dead, lost_calls)
                row["state"].append(orphan)
            for calls, counters, measurements, _ in results:
                counts.update(counters)
                for name, values in measurements.items():
                    if name not in ("wall", "cpu"):
                        samples[name].extend(values)
                assert calls == len(measurements.get("generation", []))
            row["counts"] = counts
            row["ms"] = {name: summary(values) for name, values in samples.items()}
            if await asyncio.to_thread(receive, live) != ["drained"] * len(live):
                raise RuntimeError("Accounting drain failed")
            await accounting(db, tenant, row)
            verify(row)
            if "_" in condition:
                port = ready[pipes.index(live[0])][0]
                await recover(db, tenant, token, live, port, row)
            row["passed"] = True
        except BaseException as exc:
            row["interrupted"] = type(exc).__name__
            raise
        finally:
            await asyncio.to_thread(save, row)
            print(number, condition, row.get("http"), row.get("calls"), flush=True)
            async with db.sessions.begin() as session:
                await session.execute(delete(Tenant).where(Tenant.id == tenant))


async def main() -> None:
    if not __debug__ or os.getenv("CACHERELAY_TEST_ISOLATED") != "1":
        raise SystemExit("Requires disposable isolated Compose stores")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with Redis(
        host="127.0.0.1", port=26379, protocol=3, socket_timeout=2, retry=Retry(NoBackoff(), 0)
    ) as client:
        async with open_resources(config()) as db:
            for number in range(1, 4):
                # Close both workers after a cold baseline and start their
                # replacements together against the same running stores.
                for conditions in (("startup",), CONDITIONS):
                    with replicas() as pipes:
                        await run_round(db, client, number, pipes, conditions)


if __name__ == "__main__":
    asyncio.run(main())
