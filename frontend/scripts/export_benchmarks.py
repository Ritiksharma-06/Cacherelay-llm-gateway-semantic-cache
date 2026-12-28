"""Export the verified hardened campaign as a browser-safe field projection.

Run from the repository root with python -m frontend.scripts.export_benchmarks.
"""

import argparse
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from benchmarks.report import Record, compare
from benchmarks.trace import WORKLOADS
from benchmarks.verify import verify

ROOT = Path(__file__).resolve().parents[2]
# The console presents a historical release. Recompute its protocol from
# 93c11618131158c473af8fb6ebd42faff4403d38, independently of today's gateway.
HARDENED_PROTOCOL = "384c473a0c951ec85f50e807732959cbb7f52995dbe28a7abab66b51022c505d"
HARDENED_CHECKPOINTS = "aa59e674794f20827a7d674e9efb80a556d187f30536afb31138e4516415a052"
FIELDS = (
    "workload",
    "variant",
    "warm",
    "replicas",
    "rate",
    "seconds",
    "vus",
    "latency_ms",
    "rep",
    "profile",
    "trace_sha256",
    "n",
    "rps",
    "client_p50",
    "client_p95",
    "client_p99",
    "hit_pct",
    "exact",
    "semantic",
    "miss",
    "bypass",
    "coalesced",
    "calls",
    "errors",
    "expected429",
    "dropped_iterations",
    "complete",
    "gen_usd",
    "saved_usd",
    "reduction_pct",
    "lookup_mean_ms",
)


class Campaign(TypedDict):
    protocol: str
    runs: list[Record]


def project(directory: Path) -> Campaign:
    digest = hashlib.sha256()
    rows = []
    for path in sorted(directory.glob("*.json")):
        row = verify(path, HARDENED_PROTOCOL)
        content = path.read_text(encoding="utf-8")
        digest.update(path.name.encode() + b"\0" + content.encode() + b"\0")
        raw = json.loads(content)
        started = datetime.fromisoformat(raw["started"])
        if started.utcoffset() is None:
            raise ValueError(f"Missing timestamp offset in {path.name}")
        if row["variant"] not in ("A", "B", "C", "D") or row["workload"] not in WORKLOADS:
            raise ValueError(f"Unexpected scenario in {path.name}")
        if not row["complete"] or row["negative_hits"] or row["quota_ok"] is False:
            raise ValueError(f"Unverified result in {path.name}")
        # The protocol binds source and replay inputs, not arbitrary JSON values
        # inside the k6 summary. Never publish nested data in a scalar field.
        for key in ("client_p50", "client_p95", "client_p99", "rps"):
            value = row[key]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"Invalid {key} in {path.name}")
        for key in ("replicas", "rate", "seconds", "vus", "latency_ms", "rep"):
            if type(row[key]) is not int or row[key] < 0:
                raise ValueError(f"Invalid {key} in {path.name}")
        if type(row["warm"]) is not bool or type(row["profile"]) is not bool:
            raise ValueError(f"Invalid campaign flags in {path.name}")
        row.update(
            source=path.name, started=started.isoformat(), warm_requests=raw["warm_requests"]
        )
        rows.append(row)
    if not rows:
        raise ValueError("No hardened checkpoints")
    if len(rows) == 96 and digest.hexdigest() != HARDENED_CHECKPOINTS:
        raise ValueError("Historical checkpoint contents changed")
    compare(rows)
    return {
        "protocol": HARDENED_PROTOCOL,
        "runs": [
            {
                key: str(row[key])
                if key in {"gen_usd", "saved_usd"} and row[key] is not None
                else row[key]
                for key in ("source", "started", "warm_requests", *FIELDS)
            }
            for row in rows
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "frontend/src/features/benchmarks/hardened.json"
    campaign = project(ROOT / "benchmarks/results/hardened")
    if len(campaign["runs"]) != 96:
        raise SystemExit("Expected all 96 hardened checkpoints")
    expected = json.dumps(campaign, indent=2, allow_nan=False) + "\n"
    if args.check:
        if output.read_text(encoding="utf-8") != expected:
            raise SystemExit("Benchmark projection is outdated. Regenerate it with this module.")
    else:
        output.write_text(expected, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
