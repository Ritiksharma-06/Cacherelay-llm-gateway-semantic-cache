"""Run three matched warm trials through the disposable TLS verification overlay."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.run import protocol_digest, replay


def run(*args: str, data: str = "", key: str = "") -> str:
    return subprocess.check_output(
        ["docker", "compose", "run", "--rm", "--no-deps", "-T", *args],
        env=dict(os.environ, BENCH_KEY=key),
        input=data,
        text=True,
        timeout=390,
    )


def verify(row: dict[str, Any]) -> None:
    load = row["k6"]
    n = load["http_reqs"]["count"]
    assert sum(r["requests_total"] for r in row["replicas"]) == n
    assert sum(r["accounting_persisted_total"] for r in row["replicas"]) == n
    assert all(r["requests_total"] > 0 for r in row["replicas"])
    assert not any(r.get("accounting_dropped_total") for r in row["replicas"])
    assert not any(r.get("provider_calls_total") for r in row["replicas"])
    assert row["usage"]["requests"]["n"] == n and not row["usage"]["attempts"]
    assert load["unexpected"]["count"] == 0 and load["EXACT_HIT"]["count"] == n
    assert n == 30000 and not load["dropped_iterations"]["count"]
    assert load["hit_ms"]["p(95)"] <= 30


def main() -> None:
    if not __debug__ or os.getenv("CACHERELAY_TEST_ISOLATED") != "1":
        raise SystemExit("Requires the disposable verification project and assertions")
    seeds, rows, digest = replay("exact", True)
    assert len(seeds) == 10
    config = dict(
        urls=["https://edge"],
        workload="exact",
        mode="exact",
        vus=32,
        rate=100,
        seconds=300,
        diagnose=True,
    )
    plan = Path(os.environ["TLS_DIR"]) / "plan.json"
    plan.write_text(json.dumps(dict(config, rows=rows)), encoding="utf-8")
    output = Path("benchmarks/results/local/ingress.jsonl")
    output.parent.mkdir(exist_ok=True, parents=True)
    failures = 0
    for number in range(1, 4):
        row: dict[str, Any] = dict(
            round=number, config=config, trace=digest, protocol=protocol_digest(), passed=False
        )
        try:
            state = json.loads(run("probe", "prepare"))
            key = state.pop("key")
            row["utc"] = state["start"]
            row["k6"] = json.loads(run("-e", "BENCH_KEY", "load", key=key))
            row.update(json.loads(run("probe", "finish", data=json.dumps(state))))
            verify(row)
            row["passed"] = True
        except AssertionError:
            failures += 1
        finally:
            with output.open("a", encoding="utf-8") as stream:
                print(json.dumps(row, separators=(",", ":")), file=stream)
            print(number, row["passed"], row.get("k6"), flush=True)
    if failures:
        raise SystemExit(f"{failures} TLS trials failed acceptance")


if __name__ == "__main__":
    main()
