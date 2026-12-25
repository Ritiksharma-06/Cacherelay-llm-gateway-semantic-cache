"""Trace v1. Labels refer to intent relative to an anchor, never a predicted hit."""

import random
from dataclasses import dataclass

from benchmarks.evaluate import read_pairs

SEED = 61223
WORKLOADS = ("mixed", "exact", "unique", "paraphrase", "negative", "burst", "quota")


@dataclass(frozen=True)
class Row:
    text: str
    kind: str
    anchor: str | None = None


def trace(workload: str, warm: bool) -> tuple[list[str], list[Row]]:
    rng = random.Random(SEED)
    pairs = read_pairs()
    groups: dict[str, list[str]] = {}
    for pair in pairs:
        if pair.equivalent:
            groups.setdefault(pair.seed, []).append(pair.query)
    anchors = sorted(key for key, values in groups.items() if len(values) == 3)
    rng.shuffle(anchors)
    if workload == "negative":
        negatives = [Row(p.query, "negative", p.seed) for p in pairs if p.mandatory]
        rng.shuffle(negatives)
        rows = negatives[: 100 if warm else 50]
        anchors = [r.anchor for r in rows if r.anchor]
    elif workload in {"burst", "quota", "exact"}:
        anchors = anchors[: 1 if workload != "exact" else 10]
        rows = [Row(rng.choice(anchors), "exact") for _ in range(100)]
        if not warm:
            rows = rows[len(anchors) :]
    elif workload == "unique":
        anchors = []
        rows = [Row("Workspace document", "unique") for _ in range(100)]
    elif workload in {"mixed", "paraphrase"}:
        anchors = anchors[: 12 if workload == "mixed" else 25]
        rows = [Row(q, "paraphrase", a) for a in anchors for q in groups[a]]
        if workload == "mixed":
            rows = rows[:35] + [Row(rng.choice(anchors), "exact") for _ in range(25)]
        rows += [
            Row("Workspace document", "unique")
            for _ in range(100 - len(rows) - (0 if warm else len(anchors)))
        ]
    else:
        raise ValueError(workload)
    rng.shuffle(rows)
    if warm:
        return anchors, rows
    return [], [Row(a, "seed") for a in anchors] + rows


def payload(text: str) -> dict[str, object]:
    return {"model": "fake-chat", "temperature": 0, "messages": [{"role": "user", "content": text}]}
