"""Launch one isolated cohort at a time. Run from the repository root."""

import argparse
import asyncio
import hashlib
import json
import multiprocessing as mp
import os
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, redirect_stderr
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from app.cache.faq import WORKLOAD
from app.core.lifespan import Resources, open_resources
from app.db.identity import issue_key
from app.db.models import Tenant, TenantPolicy
from benchmarks.measure import accounting, drained, resources_state, sample
from benchmarks.server import serve, settings
from benchmarks.trace import SEED, WORKLOADS, payload, trace

ROOT = Path(__file__).parent


def protocol_digest() -> str:
    """Do not resume across gateway, pricing, dependency or harness changes."""
    project = ROOT.parent
    files = [
        *project.joinpath("app").rglob("*.py"),
        *project.glob("requirements*.lock"),
        *(ROOT / name for name in ("load.js", "run.py", "server.py", "measure.py", "trace.py")),
    ]
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(project).as_posix()):
        digest.update(path.relative_to(project).as_posix().encode() + b"\0")
        digest.update(path.read_text(encoding="utf-8").encode() + b"\0")
    return digest.hexdigest()


def replay(workload: str, warm: bool) -> tuple[list[str], list[dict[str, object]], str]:
    seeds, rows = trace(workload, warm)
    requests: list[dict[str, object]] = [
        dict(payload=payload(row.text), kind=row.kind) for row in rows
    ]
    encoded = json.dumps([seeds, requests], sort_keys=True).encode()
    return seeds, requests, hashlib.sha256(encoded).hexdigest()


def verify_warmup(mode: str, count: int, deltas: list[dict[str, int]]) -> dict[str, int]:
    def total(metric: str) -> int:
        return sum(int(m.get(metric, 0)) for m in deltas)

    stored = total("cache_events_total.stored")
    indexed = total("cache_events_total.semantic_stored")
    embedded = total("embeddings_total.success")
    required = count if mode == "semantic" else 0
    if (
        total("provider_calls_total") != count
        or total("requests_total") != count
        or total("accounting_persisted_total") != count
        or stored != (0 if mode == "off" else count)
        or embedded != required
        or indexed != required
    ):
        raise RuntimeError("Incomplete prewarm or accounting. No timed load started.")
    return dict(stored=stored, indexed=indexed, embedded=embedded)


def worker(port: int, variant: str, latency: int, stop: Any, profile: str | None) -> None:
    with open(os.devnull, "w") as sink, redirect_stderr(sink):
        serve(port, variant, latency, stop, profile)


@asynccontextmanager
async def cluster(
    client: httpx.AsyncClient, variant: str, args: argparse.Namespace
) -> AsyncIterator[tuple[list[str], list[Any]]]:
    psutil = import_module("psutil")
    ctx = mp.get_context("spawn")
    stop = ctx.Event()
    children = []
    urls = []
    try:
        for i in range(args.replicas):
            port = 28101 + i
            url = f"http://127.0.0.1:{port}"
            try:
                await client.get(url + "/health/live")
            except httpx.ConnectError:
                pass
            else:
                raise RuntimeError("Benchmark port in use")
            profile = str(args.output / f"{variant}-{i}.prof") if args.profile else None
            p = ctx.Process(target=worker, args=(port, variant, args.latency, stop, profile))
            p.start()
            children.append(p)
            urls.append(url)
            async with asyncio.timeout(120):
                while p.is_alive():
                    try:
                        if (await client.get(url + "/health/ready")).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    await asyncio.sleep(0.25)
                else:
                    raise RuntimeError(
                        f"Gateway {variant} failed; D requires approved FAQ_EVAL_MODEL"
                    )
        yield urls, [psutil.Process(p.pid) for p in children]
    finally:
        stop.set()
        for p in children:
            await asyncio.to_thread(p.join, 12)
            if p.is_alive():
                p.terminate()
                p.join(5)


async def execute(
    db: Resources,
    client: httpx.AsyncClient,
    urls: list[str],
    processes: list[Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    workload = config["workload"]
    warm, rows, digest = replay(workload, config["warm"])
    if digest != config["trace_sha256"]:
        raise RuntimeError("Trace changed since planning")
    tenant = uuid4()
    key, token = issue_key(tenant)
    quota = workload == "quota"
    rpm, burst = (1, 2) if quota else (60000, 1000)
    async with db.sessions.begin() as session:
        session.add(Tenant(id=tenant, name="bench-v1"))
        await session.flush()
        session.add_all(
            [
                key,
                TenantPolicy(
                    tenant_id=tenant,
                    allowed_models=["fake-chat"],
                    tenant_rpm=rpm,
                    key_rpm=rpm,
                    tenant_burst=burst,
                    key_burst=burst,
                    exact_ttl_seconds=600,
                    semantic_workload=WORKLOAD,
                ),
            ]
        )
    mode = {"A": "off", "B": "exact", "C": "exact", "D": "semantic"}[config["variant"]]
    initial = await drained(client, urls) if warm else []
    plan = json.dumps(
        dict(
            config,
            mode=mode,
            urls=urls,
            rows=rows,
        )
    )
    for i, seed in enumerate(warm):
        response = await client.post(
            urls[i % len(urls)] + "/v1/chat/completions",
            json=payload(seed),
            headers={"Authorization": "Bearer " + token, "X-Cache-Mode": mode},
        )
        response.raise_for_status()
        if response.headers["x-cache-status"] != ("BYPASS" if mode == "off" else "MISS"):
            raise RuntimeError("Unexpected prewarm decision")
    before = await drained(client, urls)
    warmup = verify_warmup(
        mode, len(warm), [dict(a - b) for a, b in zip(before, initial, strict=True)] if warm else []
    )
    redis = await resources_state(db)
    samples = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "plan.json"
        path.write_text(plan, encoding="utf-8")
        start = datetime.now(UTC)
        proc = await asyncio.create_subprocess_exec(
            "k6",
            "run",
            "--quiet",
            "--no-usage-report",
            str(ROOT / "load.js"),
            env=dict(
                {
                    k: v
                    for k, v in os.environ.items()
                    if k.upper()
                    in {
                        "PATH",
                        "SYSTEMROOT",
                        "TEMP",
                        "TMP",
                        "HOME",
                        "USERPROFILE",
                        "APPDATA",
                        "LOCALAPPDATA",
                        "PATHEXT",
                    }
                },
                BENCH_KEY=token,
                PLAN=path.as_posix(),
            ),
            stdout=asyncio.subprocess.PIPE,
        )
        done = asyncio.create_task(proc.communicate())
        try:
            async with asyncio.timeout(config["seconds"] + 90):
                while not done.done():
                    samples.append(await sample(db, client, urls, processes))
                    await asyncio.wait([done], timeout=1)
                output, _ = await done
                samples.append(await sample(db, client, urls, processes))
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode:
            raise RuntimeError("k6 exited unsuccessfully")
    after = await drained(client, urls)
    replicas = [dict(a - b) for a, b in zip(after, before, strict=True)]
    return dict(
        config=config,
        started=start.isoformat(),
        warm_requests=len(warm),
        warmup=warmup,
        k6=json.loads(output),
        replicas=replicas,
        redis=[redis, await resources_state(db)],
        samples=samples,
        usage=await accounting(db, tenant, start),
    )


def scenarios(args: argparse.Namespace, variant: str) -> Iterator[dict[str, Any]]:
    def case(
        workload: str,
        warm: bool,
        rep: int,
        rate: int = 20,
        seconds: int = 5,
        vus: int = 32,
        latency: int = 50,
    ) -> dict[str, Any]:
        return dict(
            version=1,
            seed=SEED,
            variant=variant,
            workload=workload,
            warm=warm,
            replicas=args.replicas,
            rate=rate,
            seconds=seconds,
            vus=vus,
            latency_ms=latency,
            rep=rep,
            profile=args.profile,
        )

    if args.suite:
        for rep in range(1, 4):
            for warm in (False, True):
                yield case("mixed", warm, rep)
        yield case("exact", False, 1)
        yield case("unique", False, 1)
        yield case("paraphrase", True, 1)
        if args.replicas == 2:
            yield case("negative", True, 1)
            if variant == "C":
                yield case("quota", False, 1, vus=12)
        return
    for workload in args.workloads:
        for rep in range(1, args.repeat + 1):
            yield case(workload, args.warm, rep, args.rate, args.seconds, args.vus, args.latency)


async def main(args: argparse.Namespace) -> None:
    args.output.mkdir(parents=True, exist_ok=True)
    protocol = await asyncio.to_thread(protocol_digest)
    for checkpoint in args.output.glob("*.json"):
        existing = json.loads(checkpoint.read_text(encoding="utf-8"))
        if existing.get("config", {}).get("protocol_sha256") != protocol:
            raise ValueError("Different or legacy measurement code. Use a new output directory.")
    async with (
        httpx.AsyncClient(trust_env=False, timeout=10) as client,
        open_resources(settings("A", args.latency)) as db,
    ):
        for variant in args.variants:
            cases: list[tuple[Path, dict[str, Any]]] = []
            for config in scenarios(args, variant):
                if args.diagnose:
                    config["diagnose"] = True
                config["protocol_sha256"] = protocol
                config["trace_sha256"] = replay(config["workload"], config["warm"])[2]
                digest = hashlib.sha256(json.dumps(config).encode()).hexdigest()[:12]
                path = args.output / f"{config['workload']}-{variant}-{digest}.json"
                if path.exists():
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    if saved["config"] != config or not all(
                        saved.get(k) for k in ("usage", "k6", "redis", "replicas", "samples")
                    ):
                        raise ValueError(f"Invalid checkpoint: {path.name}")
                elif not any(p == path for p, _ in cases):
                    cases.append((path, config))
            if not cases:
                continue
            async with cluster(client, variant, args) as (urls, processes):
                for path, config in cases:
                    print(path.name, flush=True)
                    result = await execute(db, client, urls, processes, config)
                    partial = path.with_suffix(".partial")
                    partial.write_text(
                        json.dumps(result, default=str, indent=1) + "\n", encoding="utf-8"
                    )
                    partial.replace(path)
                    print(result["k6"]["http_reqs"], result["k6"]["unexpected"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--variants", nargs="+", choices=list("ABCD"), default=list("ABC"))
    parser.add_argument("--workloads", nargs="+", choices=WORKLOADS, default=["mixed"])
    parser.add_argument("--replicas", type=int, choices=(1, 2), default=2)
    parser.add_argument("--seconds", type=int, default=5)
    parser.add_argument("--rate", type=int, default=20)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--vus", type=int, default=32)
    parser.add_argument("--latency", type=int, default=50)
    parser.add_argument("--warm", action="store_true")
    parser.add_argument("--suite", action="store_true", help="Use fixed v1 release scenarios")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--diagnose", action="store_true", help="Collect bounded error codes")
    args = parser.parse_args()
    if args.suite and args.latency != 50:
        parser.error("Suite uses fixed 50 ms latency")
    if not (
        1 <= args.vus <= 256
        and 1 <= args.rate <= 1000
        and 1 <= args.seconds <= 1800
        and 0 <= args.latency <= 10000
        and 1 <= args.repeat <= 30
    ):
        parser.error("Out of bounds")
    if args.warm and {"burst", "quota"}.intersection(args.workloads):
        parser.error("Burst and quota require fresh scopes")
    asyncio.run(main(args))
