"""Opt-in pytest diagnostics for test_burst_100 on the isolated Compose stores."""

import asyncio
import json
import math
import os
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from time import perf_counter, process_time
from typing import Any

import httpx
import pytest
from redis import Redis
from redis.asyncio import BlockingConnectionPool
from redis.asyncio import Redis as AsyncRedis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

LIMIT = 4096


def summary(samples: list[float]) -> list[float]:
    ordered = sorted(samples)
    return [
        len(samples),
        *(round(ordered[math.ceil(len(samples) * p / 100) - 1], 3) for p in (50, 95, 99, 100)),
    ]


def histogram(client: Redis) -> Counter[int]:
    # Redis 8, RESP3. Convert cumulative counts to independent buckets
    # before subtracting so previously empty buckets are handled correctly.
    data = client.execute_command("LATENCY", "HISTOGRAM", "eval")  # type: ignore[no-untyped-call]
    buckets = data.get(b"eval", {}).get(b"histogram_usec", {})
    counts: Counter[int] = Counter()
    previous = 0
    for bound, count in sorted(buckets.items()):
        counts[bound] = count - previous
        previous = count
    return counts


class Burst:
    def __init__(self) -> None:
        self.samples: dict[str, list[float]] = defaultdict(list)
        self.counts: Counter[str] = Counter()
        self.started = ""
        self.start = self.cpu = 0.0
        self.timer: asyncio.TimerHandle | None = None
        self.stop = Event()
        self.stall = os.getenv("BURST_STALL_WRITES") == "1"
        self.pool_size = 0
        self.checkout_started = False

    def record(self, name: str, seconds: float) -> None:
        values = self.samples[name]
        if len(values) < LIMIT:
            values.append(1000 * seconds)
        else:
            self.counts["overflow"] += 1

    def tick(self, target: float) -> None:
        now = perf_counter()
        lag = max(0, now - target)
        self.record("lag", lag)
        if self.checkout_started:
            self.record("lag_after_checkout_start", lag)
        self.timer = asyncio.get_running_loop().call_later(0.02, self.tick, now + 0.02)

    def ping(self, client: Redis) -> None:
        # Independent of the gateway event loop and both application pools.
        while not self.stop.wait(0.05):
            if not self.started:
                continue
            start = perf_counter()
            try:
                client.ping()
            except RedisError:
                self.counts["ping_error"] += 1
            finally:
                self.record("ping", perf_counter() - start)

    def install(self, patch: pytest.MonkeyPatch) -> None:
        # Pytest imports plugins before coverage starts. Load gateway code
        # only when the target fixture runs.
        from app.cache.exact import PUBLISH, RELEASE, ExactCache
        from app.core.config import Settings
        from app.providers.fake import FakeProvider
        from app.telemetry import Metrics

        post = httpx.AsyncClient.post

        async def submit(client: httpx.AsyncClient, *args: Any, **kwargs: Any) -> httpx.Response:
            if not self.started:
                self.started = datetime.now(UTC).isoformat()
                self.cpu = process_time()
                self.start = perf_counter()
                self.timer = asyncio.get_running_loop().call_later(
                    0.02, self.tick, self.start + 0.02
                )
            self.counts["sent"] += 1
            start = perf_counter()
            try:
                response = await post(client, *args, **kwargs)
                if response.status_code == 200:
                    outcome = "ok"
                else:
                    code = response.json()["error"]["code"]
                    outcome = code if code in ("coordination_busy", "timeout") else "other"
                self.counts[outcome] += 1
                return response
            finally:
                self.record("http", perf_counter() - start)
                if len(self.samples["http"]) == 100:
                    self.finish()

        patch.setattr(httpx.AsyncClient, "post", submit)
        init = ExactCache.__init__

        def observe(
            cache: ExactCache, redis: AsyncRedis, settings: Settings, metrics: Metrics
        ) -> None:
            init(cache, redis, settings, metrics)
            self.pool_size = settings.redis_max_connections
            for instrument, label in (
                (metrics.wait, "follower"),
                (metrics.cache_queue, "semaphore"),
                (metrics.auth_checkout, "auth_checkout"),
            ):
                original = instrument.observe

                def capture(value: float, name: str = label, call: Any = original) -> None:
                    if self.started and not self.stop.is_set():
                        self.record(name, value)
                    call(value)

                patch.setattr(instrument, "observe", capture)

        patch.setattr(ExactCache, "__init__", observe)

        def time_method(cls: type, method: str, label: str) -> None:
            original = getattr(cls, method)

            async def timed(obj: Any, *args: Any, **kwargs: Any) -> Any:
                if not self.started or self.stop.is_set():
                    return await original(obj, *args, **kwargs)
                name = args[1] if method == "_command" else label
                if method == "get_connection":
                    self.checkout_started = True
                    if not obj.can_get_connection():
                        self.counts["pool_full"] += 1
                if method == "ensure_connection" and not args[0].is_connected:
                    name = "connect"
                start = perf_counter()
                try:
                    # Fault only this test's clients. Never pause the Redis server.
                    if (
                        self.stall
                        and name == "send_reply"
                        and len(args) > 3
                        and args[3] in (PUBLISH, RELEASE)
                    ):
                        await asyncio.sleep(0.25)
                    return await original(obj, *args, **kwargs)
                except BaseException:
                    self.counts[name + "_failed"] += 1
                    raise
                finally:
                    self.record(name, perf_counter() - start)

            patch.setattr(cls, method, timed)

        time_method(BlockingConnectionPool, "get_connection", "checkout")
        time_method(BlockingConnectionPool, "ensure_connection", "validate")
        time_method(AsyncRedis, "_send_command_parse_response", "send_reply")
        time_method(ExactCache, "_command", "")
        time_method(ExactCache, "snapshot", "snapshot_total")
        time_method(FakeProvider, "complete", "generation")

    def finish(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
            self.record("wall", perf_counter() - self.start)
            self.record("cpu", process_time() - self.cpu)
        self.stop.set()


@pytest.fixture(autouse=True)
def measure_burst(request: pytest.FixtureRequest) -> Iterator[None]:
    if request.node.name.split("[")[0] != "test_burst_100":
        yield
        return
    if os.getenv("CACHERELAY_TEST_ISOLATED") != "1":
        raise pytest.UsageError("Use isolated Compose stores for burst diagnostics")
    burst = Burst()
    # Do not request pytest's shared monkeypatch fixture. That would also
    # extend unrelated fault patches through integration fixture cleanup.
    with (
        pytest.MonkeyPatch.context() as patch,
        Redis(
            host="127.0.0.1", port=26379, protocol=3, socket_timeout=1, retry=Retry(NoBackoff(), 0)
        ) as client,
    ):
        burst.install(patch)
        before = histogram(client)
        thread = Thread(target=burst.ping, args=(client,), daemon=True)
        thread.start()
        try:
            yield
        finally:
            burst.finish()
            thread.join(timeout=3)
            row = {
                "utc": burst.started,
                "pool": burst.pool_size,
                "stall": burst.stall,
                "counts": burst.counts,
                "eval_us": histogram(client) - before,
                "ms": {k: summary(v) for k, v in burst.samples.items()},
            }
            path = Path("benchmarks/results/local/bursts.jsonl")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as output:
                print(json.dumps(row), file=output)
