"""Offline, one seeded entry per pair. Run from repository root."""

import argparse
import asyncio
import csv
import hashlib
import json
import math
import platform
from importlib.metadata import version
from itertools import combinations
from pathlib import Path
from time import perf_counter

from app.cache.faq import QUESTIONS, WORKLOAD, accept, signature
from app.embeddings import VERSION, LocalEmbedding, cosine
from benchmarks.dataset import DATA, Pair, pairs

type Scored = list[tuple[Pair, float]]


def read_pairs() -> list[Pair]:
    with DATA.open(encoding="utf-8", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, []) != list(Pair._fields):
            raise ValueError("Unexpected FAQ dataset header")
        rows = [
            Pair(split, area, kind, int(label), int(required), a, b)
            for split, area, kind, label, required, a, b in reader
        ]
    # Check the published labels and split before calibration.
    if rows != list(pairs()):
        raise ValueError("Dataset differs from the versioned FAQ source")
    tune_text, held_text = [
        {q for r in rows if r.split == split for q in (r.seed, r.query)}
        for split in ("tune", "held")
    ]
    if (
        tune_text & held_text
        or tune_text | held_text != QUESTIONS
        or {r.area for r in rows if r.split == "tune"} & {r.area for r in rows if r.split == "held"}
        or len({frozenset((r.seed, r.query)) for r in rows}) != len(rows)
    ):
        raise ValueError("FAQ split overlap, duplicate pair or catalog mismatch")
    return rows


def metrics(rows: Scored, threshold: float) -> dict[str, int | float | None]:
    hits = [row for row, score in rows if accept(row.seed, row.query, score, threshold)]
    tp = sum(row.equivalent for row in hits)
    positives = sum(row.equivalent for row, _ in rows)
    return dict(
        threshold=threshold,
        pairs=len(rows),
        positives=positives,
        hits=len(hits),
        tp=tp,
        hard_negatives=len(rows) - positives,
        false_accepts=len(hits) - tp,
        mandatory=sum(row.mandatory for row, _ in rows),
        mandatory_hits=sum(row.mandatory for row in hits),
        precision=tp / len(hits) if hits else None,
        recall=tp / positives if positives else None,
    )


def passes(result: dict[str, int | float | None]) -> bool:
    return (result["precision"] or 0) >= 0.99 and result["mandatory_hits"] == 0


def tune(rows: Scored) -> tuple[float, list[dict[str, int | float | None]]]:
    if not rows or any(row.split != "tune" for row, _ in rows):
        raise ValueError("Calibration requires tuning data only")
    sweep = [metrics(rows, i / 100) for i in range(50, 101)]
    # Maximize recall subject to the gate. Prefer stricter ties.
    viable = [r for r in sweep if passes(r)]
    if not viable:
        raise ValueError("No qualifying threshold. Keep semantic reuse disabled.")
    best = max(viable, key=lambda r: (r["tp"] or 0, r["threshold"] or 0))
    return float(best["threshold"] or 0), sweep


async def evaluate(directory: Path, output: Path | None = None) -> None:
    rows = read_pairs()
    model = LocalEmbedding(directory)
    times: list[float] = []
    encode: dict[str, bytes] = {}

    async def score(split: str) -> Scored:
        scored = []
        for row in rows:
            if row.split != split:
                continue
            for text in (row.seed, row.query):
                if text not in encode:
                    start = perf_counter()
                    async with asyncio.timeout(1):
                        encode[text] = await model.embed(text)
                    times.append(1000 * (perf_counter() - start))
            scored.append((row, cosine(encode[row.seed], encode[row.query])))
        return scored

    try:
        async with asyncio.timeout(120):
            await model.start()
        threshold, sweep = tune(await score("tune"))
        held = await score("held")
    finally:
        model.close()
    result = metrics(held, threshold)
    errors = [
        dict(row._asdict(), score=s)
        for row, s in held
        if accept(row.seed, row.query, s, threshold) != row.equivalent
    ]
    # Supplemental audit only, after freezing the threshold and scoring held.
    labeled = {frozenset((r.seed, r.query)) for r in rows}
    signatures = {text: signature(text) for text in encode}
    unexpected = [
        (a, b)
        for a, b in combinations(encode, 2)
        if frozenset((a, b)) not in labeled
        and signatures[a] == signatures[b]
        and accept(a, b, cosine(encode[a], encode[b]), threshold)
    ]
    times.sort()
    report = dict(
        workload=WORKLOAD,
        model=VERSION,
        python=platform.python_version(),
        platform=platform.platform(),
        cpu=platform.processor(),
        packages={
            name: version(name)
            for name in ("torch", "transformers", "tokenizers", "safetensors", "numpy")
        },
        dataset_sha256=hashlib.sha256(DATA.read_text(encoding="utf-8").encode()).hexdigest(),
        embedding_ms={f"p{p}": times[math.ceil(len(times) * p / 100) - 1] for p in (50, 95, 99)},
        encoded=len(times),
        tuning=sweep,
        held=result,
        gate=passes(result) and not unexpected,
        unlabelled_hits=unexpected,
        errors=errors,
    )
    await asyncio.to_thread(
        (output or DATA.with_suffix(".json")).write_text,
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )
    print(result, "gate", report["gate"], "embedding ms", report["embedding_ms"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, default=DATA.with_suffix(".json"))
    args = parser.parse_args()
    asyncio.run(evaluate(args.directory, args.output))
