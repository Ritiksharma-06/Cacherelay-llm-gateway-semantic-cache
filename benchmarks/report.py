"""Generate per-run comparison CSV and charts from sanitized checkpoints."""

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

type Record = dict[str, Any]


def summarize(raw: Record) -> Record:
    c = raw["config"]
    k = raw["k6"]
    usage = raw["usage"]
    samples = raw["samples"]
    r0, r1 = raw["redis"]

    def count(key: str) -> int:
        return int(k[key]["count"])

    def metric(name: str) -> float:
        return sum(r.get(name, 0) for r in raw["replicas"])

    def mean(op: str) -> float | None:
        n = metric("cache_duration_seconds_count." + op)
        return round(1000 * metric("cache_duration_seconds_sum." + op) / n, 3) if n else None

    attempts = usage["attempts"]

    def total(kind: str, status: str | None = None) -> int:
        return sum(
            a["n"]
            for a in attempts
            if a["kind"] == kind and (status is None or a["status"] == status)
        )

    def times(kind: str) -> list[float | None]:
        return next(
            (
                [round(v, 2) for v in a["ms"]]
                for a in attempts
                if a["kind"] == kind and a["status"] == "success"
            ),
            [None] * 3,
        )

    n = count("http_reqs")
    calls = int(metric("provider_calls_total"))
    errors = count("unexpected")
    hits = count("EXACT_HIT") + count("SEMANTIC_HIT")
    ok = n - errors - count("expected429")
    # All admitted synthetic requests opt in with temperature zero outside A.
    # A degraded cache bypass is still eligible and must not inflate the hit rate.
    eligible = 0 if c.get("variant") == "A" else ok
    gateway = usage["requests"]["gateway_ms"] or [None] * 3
    delivered = count("MISS") + count("BYPASS")
    complete = (
        calls == total("generation")
        and n == usage["requests"]["n"]
        and n == metric("requests_total")
        and total("generation", "success") == delivered
        and ok == delivered + hits + count("COALESCED")
        and not metric("accounting_dropped_total")
    )
    if c.get("variant"):
        # All four benchmark modes use the non-failing fake. Fail closed on
        # missing counters, silently disabled cache modes or partial accounting.
        complete = complete and (
            len(raw["replicas"]) == c["replicas"]
            and metric("successful_chats_total") == ok
            and metric("accounting_persisted_total") == n
            and metric("successful_chat_attempts_total") == delivered
            and metric("embeddings_total.success") == total("embedding", "success")
            and (c["variant"] != "A" or count("BYPASS") == ok)
            and (c["variant"] == "D" or not (total("embedding") or count("SEMANTIC_HIT")))
            and (c["variant"] != "B" or not count("COALESCED"))
        )

    def tokens(kind: str, field: str) -> int | None:
        values = [a[field] for a in attempts if a["kind"] == kind]
        return sum(values) if complete and None not in values else None

    known = sum(
        (
            Decimal(a["known_usd"])
            for a in attempts
            if a["kind"] == "generation" and a["known_usd"] is not None
        ),
        Decimal(0),
    )
    unknown = sum(
        a["unknown"] if a["known_usd"] is not None else a["n"]
        for a in attempts
        if a["kind"] == "generation"
    )
    quota_ok = None
    if c.get("workload") == "quota":
        quota_ok = (
            c["vus"] == n
            and ok == min(2, n)
            and not errors
            and count("expected429") == max(0, n - 2) == metric("rate_limited_total")
        )
    row = dict(
        c,
        n=n,
        rps=round(k["http_reqs"].get("rate", 0), 3),
        errors=errors,
        expected429=count("expected429"),
        quota_ok=quota_ok,
        dropped_iterations=count("dropped_iterations"),
        replica_n="/".join(str(int(r.get("requests_total", 0))) for r in raw["replicas"]),
        eligible=eligible,
        exact=count("EXACT_HIT"),
        semantic=count("SEMANTIC_HIT"),
        negative_hits=count("negativeHit"),
        miss=count("MISS"),
        bypass=count("BYPASS"),
        coalesced=count("COALESCED"),
        hit_pct=round(100 * hits / eligible, 2) if eligible else None,
        reuse_all_pct=round(100 * (hits + count("COALESCED")) / n, 2) if n else None,
        calls=calls,
        max_generation_overlap=usage.get("generation_overlap", 0 if not calls else None),
        # Only the deterministic, non-failing fake is enabled. Count delivered
        # generations independently of the best-effort persistence path.
        generated=delivered,
        persisted_generations=total("generation", "success"),
        embeddings=total("embedding"),
        encoded=total("embedding", "success"),
        embed_busy=int(metric("embeddings_total.busy")),
        embedding_tokens=tokens("embedding", "inputs"),
        gen_unknown=unknown if complete else None,
        gen_usd=known if complete and not unknown else None,
        embed_unknown=sum(a["unknown"] for a in attempts if a["kind"] == "embedding")
        if complete
        else None,
        input_tokens=tokens("generation", "inputs"),
        output_tokens=tokens("generation", "outputs"),
        reduction_pct=None,
        saved_usd=None,
        lookup_mean_ms=mean("lookup"),
        snapshot_mean_ms=mean("snapshot"),
        search_mean_ms=mean("semantic_search"),
        redis_mb=round(r1["used_memory"] / 2**20, 2),
        vector_mb=r1["vector_mb"],
        redis_commands=r1["total_commands_processed"] - r0["total_commands_processed"],
        redis_cpu_s=round(sum(r1[k] - r0[k] for k in ("used_cpu_sys", "used_cpu_user")), 3),
        gateway_cpu_s=round(sum(samples[-1]["cpu_s"]) - sum(samples[0]["cpu_s"]), 3),
        peak_rss_mb=round(max(sum(s["rss"]) for s in samples) / 2**20, 2),
        peak_pool=max(max(s["pool"]) for s in samples),
        peak_inflight=max(max(s["inflight"]) for s in samples),
        pg_connections=max(s["pg"]["connections"] for s in samples),
        pg_waiting=max(s["pg"]["waiting"] for s in samples),
        queue_peak=max(max(s["queue"]) for s in samples),
        write_failures=int(metric("accounting_failures_total")),
        lost=int(metric("accounting_dropped_total")),
        persisted=usage["requests"]["n"],
        complete=complete,
    )
    for i, (p, key) in enumerate([(50, "med"), (95, "p(95)"), (99, "p(99)")]):
        row[f"client_p{p}"] = k["client_ms"].get(key)
        row[f"http_p{p}"] = k["http_req_duration"].get(key)
        row[f"hit_p{p}"] = k["hit_ms"].get(key) if row["exact"] else None
        row[f"gateway_p{p}"] = round(gateway[i], 2) if gateway[i] is not None else None
        for kind in ("generation", "embedding"):
            row[f"{kind}_p{p}"] = times(kind)[i]
    return row


def compare(rows: list[Record]) -> None:
    def key(r: Record) -> tuple[Any, ...]:
        return (r.get("diagnose", False), r.get("protocol_sha256"), r.get("trace_sha256")) + tuple(
            r[k]
            for k in (
                "version",
                "seed",
                "workload",
                "warm",
                "replicas",
                "rate",
                "seconds",
                "vus",
                "latency_ms",
                "rep",
                "profile",
            )
        )

    if len({(key(r), r["variant"]) for r in rows}) != len(rows):
        raise ValueError("Duplicate measurement for the same repetition")
    baselines = {key(r): r for r in rows if r["variant"] == "A"}
    for row in rows:
        row["reduction_pct"] = row["saved_usd"] = None
        base = baselines.get(key(row))
        if not base or not base["calls"] or base["n"] != row["n"]:
            continue
        scheduled = (
            row["vus"] if row["workload"] in {"burst", "quota"} else (row["rate"] * row["seconds"])
        )
        if row["n"] != scheduled:
            continue
        if any(
            not r.get("complete", True)
            or r["errors"]
            or r["dropped_iterations"]
            or r["expected429"]
            or r["negative_hits"]
            or r.get("quota_ok") is False
            for r in (base, row)
        ):
            continue
        row["reduction_pct"] = round(100 * (1 - row["calls"] / base["calls"]), 2)
        if row["gen_usd"] is not None and base["gen_usd"] is not None:
            row["saved_usd"] = base["gen_usd"] - row["gen_usd"]


def queue_chart(directory: Path, rows: list[Record]) -> None:
    series = [
        r
        for r in rows
        if (
            r["seconds"],
            r["rate"],
            r["workload"],
            r["warm"],
            r["variant"],
            r["rep"],
            r["vus"],
            r["profile"],
        )
        == (300, 100, "exact", True, "C", 1, 32, False)
    ]
    if len(series) != 2 or {r["replicas"] for r in series} != {1, 2}:
        return
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 340" role="img">',
        "<title>Maximum writer queue depth per replica during the five-minute run</title>",
        '<rect width="860" height="340" fill="#101f30" rx="10"/>',
        '<g font-family="sans-serif" font-size="14" fill="#eff5ff">',
        '<text x="26" y="32" font-size="19">Pending usage records per busiest writer</text>',
        '<text x="26" y="55">100 offered RPS · warm exact hits · queue capacity 1,024</text>',
    ]
    for value in range(0, 1025, 256):
        y = 280 - value * 200 / 1024
        svg.append(f'<path stroke="#385367" d="M78 {y} H830"/>')
        svg.append(f'<text x="64" y="{y + 5}" text-anchor="end">{value}</text>')
    for r in series:
        n = r["replicas"]
        color = "#ffad69" if n == 1 else "#54dbcd"
        raw = json.loads((directory / r["source"]).read_text(encoding="utf-8"))
        depth = [max(s["queue"]) for s in raw["samples"]]
        points = " ".join(
            f"{78 + i * 752 / (len(depth) - 1):.1f},{280 - d * 200 / 1024:.1f}"
            for i, d in enumerate(depth)
        )
        svg.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{points}"/>')
        svg.append(
            f'<text x="{510 + 148 * (n - 1)}" y="32" fill="{color}">{n} replica'
            f"{'s' if n == 2 else ''} · {len(depth)} pts</text>"
        )
    svg.append(
        '<text x="78" y="313">Start</text><text x="320" y="313">'
        'Sample order within each run</text><text x="792" y="313">End</text></g></svg>'
    )
    (directory / "queue.svg").write_text("\n".join(svg) + "\n", encoding="utf-8")


def report(directory: Path) -> None:
    rows: list[Record] = [
        dict(summarize(json.loads(p.read_text(encoding="utf-8"))), source=p.name)
        for p in sorted(directory.glob("*.json"))
    ]
    if not rows:
        raise ValueError("No benchmark checkpoints")
    if len({(r["version"], r["seed"], r.get("protocol_sha256")) for r in rows}) > 1:
        raise ValueError("Separate measurement protocols and seeds before summarizing")
    traces: dict[tuple[str, bool], set[str | None]] = defaultdict(set)
    for r in rows:
        traces[r["workload"], r["warm"]].add(r.get("trace_sha256"))
    if any(len(group) > 1 for group in traces.values()):
        raise ValueError("Inconsistent traces for the same workload and cache state")
    compare(rows)
    queue_chart(directory, rows)
    with (directory / "runs.csv").open("w", encoding="utf-8", newline="") as file:
        fields = list(dict.fromkeys(k for row in rows for k in row))
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    groups: dict[str, list[Record]] = defaultdict(list)
    for row in rows:
        if (
            row["workload"] == "mixed"
            and not row["profile"]
            and not row.get("diagnose")
            and (row["seconds"], row["rate"], row["vus"], row["latency_ms"]) == (5, 20, 32, 50)
        ):
            state = "warm" if row["warm"] else "cold"
            groups[f"{row['replicas']} {state} {row['variant']}"].append(row)
    if not groups:
        return
    lines = [
        "# Mixed workload",
        "",
        "Median and range of per-run measurements. Each block represents five generation attempts.",
        "",
        "~~~text",
        "Rep State  Mode Runs   RPS    p50   p95 [min, max]    p99   Calls",
    ]
    for label, group in sorted(groups.items()):

        def values(name: str, records: list[Record] = group) -> list[float]:
            return [r[name] for r in records]

        p = values("client_p95")
        calls = median(values("calls"))
        lines.append(
            f"{label:14}{len(group):3} {median(values('rps')):6.2f} "
            f"{median(values('client_p50')):6.1f} {median(p):5.1f} "
            f"[{min(p):5.1f},{max(p):5.1f}] {median(values('client_p99')):6.1f} "
            f"{calls:5.0f} {'█' * round(calls / 5)}"
        )
    (directory / "summary.md").write_text("\n".join([*lines, "~~~", ""]), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    report(parser.parse_args().directory)
