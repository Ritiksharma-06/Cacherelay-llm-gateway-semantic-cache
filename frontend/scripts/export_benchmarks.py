"""Export the verified hardened campaign as a browser-safe field projection.

Run from the repository root with python -m frontend.scripts.export_benchmarks.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from benchmarks.report import compare
from benchmarks.run import protocol_digest
from benchmarks.verify import verify

ROOT = Path(__file__).resolve().parents[2]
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


def project(directory: Path) -> dict:
    protocol = protocol_digest()
    rows = []
    for path in sorted(directory.glob("*.json")):
        row = verify(path, protocol)
        raw = json.loads(path.read_bytes())
        if datetime.fromisoformat(raw["started"]).utcoffset() is None:
            raise ValueError(f"Missing timestamp offset in {path.name}")
        row.update(source=path.name, started=raw["started"], warm_requests=raw["warm_requests"])
        rows.append(row)
    if not rows:
        raise ValueError("No hardened checkpoints")
    compare(rows)
    return {
        "protocol": protocol,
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
    expected = (
        json.dumps(project(ROOT / "benchmarks/results/hardened"), indent=2, allow_nan=False) + "\n"
    )
    if args.check:
        if output.read_text(encoding="utf-8") != expected:
            raise SystemExit("Benchmark projection is outdated. Regenerate it with this module.")
    else:
        output.write_text(expected, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
