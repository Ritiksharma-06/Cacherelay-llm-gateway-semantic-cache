"""Verify source-bound checkpoints without rerunning a load or writing reports."""

import argparse
import hashlib
import json
from pathlib import Path

from benchmarks.report import Record, compare, summarize
from benchmarks.run import protocol_digest, replay


def verify(path: Path, protocol: str) -> Record:
    raw = json.loads(path.read_bytes())
    config = raw["config"]
    variant = config["variant"]
    workload = config["workload"]
    seeds, _, trace = replay(workload, config["warm"])
    tag = hashlib.sha256(json.dumps(config).encode()).hexdigest()[:12]
    if (
        path.name != f"{workload}-{variant}-{tag}.json"
        or config["protocol_sha256"] != protocol
        or config["trace_sha256"] != trace
    ):
        raise ValueError(f"Source, scenario or trace mismatch in {path.name}")
    indexed = len(seeds) if variant == "D" else 0
    if raw["warm_requests"] != len(seeds) or raw["warmup"] != {
        "stored": 0 if variant == "A" else len(seeds),
        "indexed": indexed,
        "embedded": indexed,
    }:
        raise ValueError(f"Invalid prewarm in {path.name}")
    row = summarize(raw)
    outcomes = ("miss", "bypass", "coalesced", "exact", "semantic", "errors", "expected429")
    if sum(row[k] for k in outcomes) != row["n"]:
        raise ValueError(f"HTTP totals disagree in {path.name}")
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--strict-accounting", action="store_true")
    args = parser.parse_args()
    protocol = protocol_digest()
    rows = [verify(path, protocol) for path in sorted(args.directory.glob("*.json"))]
    if not rows:
        raise ValueError("No checkpoints")
    compare(rows)
    print(f"{len(rows)} checkpoints matched {protocol} and their replay traces")
    incomplete = sum(not row["complete"] for row in rows)
    print(f"{incomplete} incomplete accounting reconciliations")
    if incomplete and args.strict_accounting:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
