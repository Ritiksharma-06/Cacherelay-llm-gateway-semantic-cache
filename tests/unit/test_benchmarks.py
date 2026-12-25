"""Release trace and comparison invariants. No load tools or credentials needed."""

import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from app.api.schemas import ChatRequest
from app.cache.faq import eligible_faq
from benchmarks.evaluate import read_pairs
from benchmarks.report import Record, compare, report, summarize
from benchmarks.run import replay, verify_warmup
from benchmarks.server import settings
from benchmarks.trace import WORKLOADS, payload, trace
from benchmarks.verify import verify


@pytest.mark.parametrize("warm", [True, False])
@pytest.mark.parametrize("name", WORKLOADS)
def test_trace(name: str, warm: bool) -> None:
    seeds, rows = trace(name, warm)
    assert (seeds, rows) == trace(name, warm)
    assert len(rows) == 100
    labels = {(p.seed, p.query): p.equivalent for p in read_pairs()}
    known = set(seeds)
    for row in rows:
        if row.kind == "exact":
            assert row.text in known
        if row.kind in {"paraphrase", "negative"}:
            assert row.anchor in known and row.text not in known
            assert eligible_faq(ChatRequest.model_validate(payload(row.text)))
            assert labels[row.anchor, row.text] == int(row.kind == "paraphrase")
        known.add(row.text)
    if name == "mixed":
        counts = Counter(row.kind for row in rows)
        assert counts["exact"] == 25
        assert counts["paraphrase"] == 35
        assert counts["unique"] + counts["seed"] == 40


def scenario(variant: str) -> Record:
    return dict(
        variant=variant,
        version=1,
        seed=1,
        workload="mixed",
        warm=True,
        replicas=2,
        rate=20,
        seconds=5,
        vus=32,
        latency_ms=50,
        rep=1,
        profile=False,
        n=100,
        errors=0,
        dropped_iterations=0,
        expected429=0,
        negative_hits=0,
        calls=100,
        gen_usd=Decimal("0.01"),
        saved_usd=None,
        reduction_pct=None,
    )


@pytest.mark.parametrize(
    "field",
    [
        "errors",
        "dropped_iterations",
        "negative_hits",
        "rep",
        "seed",
        "n",
        "replicas",
        "latency_ms",
        "rate",
        "vus",
    ],
)
def test_unmatched_comparison(field: str) -> None:
    row = scenario("C")
    row[field] += 1
    compare([scenario("A"), row])
    assert row["reduction_pct"] is None and row["saved_usd"] is None


def test_no_invented_savings() -> None:
    row = scenario("D")
    row.update(calls=110, gen_usd=None)
    compare([scenario("A"), row])
    assert row["reduction_pct"] == -10 and row["saved_usd"] is None


@pytest.mark.parametrize("field", ["trace_sha256", "protocol_sha256", "complete"])
def test_mismatched_evidence_has_no_savings(field: str) -> None:
    row = scenario("C")
    row[field] = False if field == "complete" else "different"
    compare([scenario("A"), row])
    assert row["reduction_pct"] is None and row["saved_usd"] is None


def test_warmup_requires_publication_and_persistence() -> None:
    worker = {
        "provider_calls_total": 1,
        "requests_total": 1,
        "accounting_persisted_total": 1,
        "embeddings_total.success": 1,
        "cache_events_total.stored": 1,
        "cache_events_total.semantic_stored": 1,
    }
    assert verify_warmup("semantic", 2, [worker, worker])["indexed"] == 2
    for field in worker:
        with pytest.raises(RuntimeError, match="Incomplete prewarm"):
            verify_warmup("semantic", 2, [worker, worker | {field: 0}])
    with pytest.raises(RuntimeError):
        verify_warmup("exact", 1, [worker])
    assert replay("mixed", True)[2] != replay("mixed", False)[2]


def test_benchmark_never_inherits_external_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CACHERELAY_OPENAI_API_KEY", "must-not-be-used")
    monkeypatch.setenv("FAKE_FAILURE", "timeout")
    monkeypatch.setenv("OLLAMA_MODEL", "unrelated")
    monkeypatch.setenv("DATABASE_URL", "invalid")
    monkeypatch.setenv("SEMANTIC_MODEL_DIR", "not-approved")
    config = settings("C", 50)
    assert config.fake_failure == "none"
    assert config.ollama_model is None
    assert config.cacherelay_openai_api_key is None
    assert config.semantic_model_dir is None
    assert config.database_url.get_secret_value().endswith(":25432/cacherelay_test")


def test_report_never_prices_a_cache_envelope_or_missing_work() -> None:
    sample = dict(
        queue=[0], rss=[1], cpu_s=[0], pool=[1], inflight=[1], pg=dict(connections=1, waiting=0)
    )
    redis = dict(
        used_memory=1, vector_mb=None, total_commands_processed=1, used_cpu_sys=0, used_cpu_user=0
    )
    counts = dict(
        MISS=1,
        EXACT_HIT=1,
        SEMANTIC_HIT=1,
        COALESCED=1,
        BYPASS=0,
        http_reqs=4,
        expected429=0,
        unexpected=0,
        dropped_iterations=0,
        negativeHit=0,
    )
    values = {k: {"count": v} for k, v in counts.items()}
    values.update(client_ms={}, hit_ms={}, http_req_duration={})
    attempt = dict(
        kind="generation",
        status="success",
        n=1,
        inputs=7,
        outputs=1,
        known_usd="0.000010",
        unknown=0,
        ms=[30] * 3,
    )
    usage = dict(
        requests=dict(n=4, gateway_ms=[10] * 3),
        attempts=[attempt, dict(attempt, kind="embedding", known_usd=None, unknown=1)],
    )
    metrics = dict(requests_total=4, provider_calls_total=1)
    raw = dict(
        config={},
        k6=values,
        usage=usage,
        replicas=[metrics],
        samples=[sample, sample],
        redis=[redis, redis],
    )
    result = summarize(raw)
    assert result["gen_usd"] == Decimal("0.000010") and result["embed_unknown"] == 1
    assert result["hit_pct"] == 50 and result["reuse_all_pct"] == 75
    metrics["accounting_dropped_total"] = 1
    assert summarize(raw)["gen_usd"] is None
    assert summarize(raw)["input_tokens"] is None
    metrics["accounting_dropped_total"] = 0
    metrics["provider_calls_total"] = 0
    assert not summarize(raw)["complete"]
    metrics["provider_calls_total"] = 1
    attempt.update(unknown=1, known_usd=None)
    assert summarize(raw)["gen_usd"] is None


def test_admission_and_degraded_hits() -> None:
    source = Path(__file__).resolve().parents[2] / "benchmarks/results/v1"
    quota = json.loads(next(source.glob("quota-*.json")).read_text(encoding="utf-8"))
    assert summarize(quota)["quota_ok"]
    quota["replicas"][0]["rate_limited_total"] -= 1
    assert not summarize(quota)["quota_ok"]
    sustained = json.loads((source / "exact-C-9495680c51cd.json").read_text(encoding="utf-8"))
    row = summarize(sustained)
    assert row["eligible"] == row["exact"] + row["bypass"] == 27965
    assert row["hit_pct"] == 99.96
    assert row["gen_usd"] is row["input_tokens"] is row["gen_unknown"] is None


def test_incompatible_measurements(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Duplicate"):
        compare([scenario("C"), scenario("C")])
    source = Path(__file__).resolve().parents[2] / "benchmarks/results/review"
    raw = json.loads(next(source.glob("mixed-A-*.json")).read_bytes())
    (tmp_path / "a.json").write_text(json.dumps(raw), encoding="utf-8")
    raw["config"]["trace_sha256"] = "different"
    (tmp_path / "b.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="Inconsistent traces"):
        report(tmp_path)


@pytest.mark.parametrize("campaign", ["v1", "review"])
def test_published_matrix_reconciles(tmp_path: Path, campaign: str) -> None:
    source = Path(__file__).resolve().parents[2] / "benchmarks/results" / campaign
    repetitions: Counter[tuple[int, str, bool]] = Counter()
    for path in source.glob("*.json"):
        data = path.read_bytes()
        assert b"Bearer " not in data and b"cr_" not in data
        raw = json.loads(data)
        row = summarize(raw)
        if campaign == "review":
            seeds, _, digest = replay(row["workload"], row["warm"])
            assert row["trace_sha256"] == digest
            assert raw["warm_requests"] == len(seeds)
            semantic = len(seeds) if row["variant"] == "D" else 0
            assert raw["warmup"] == {
                "stored": 0 if row["variant"] == "A" else len(seeds),
                "embedded": semantic,
                "indexed": semantic,
            }
            assert row["complete"] and not row["errors"] and not row["dropped_iterations"]
            if row["workload"] == "burst":
                assert row["calls"] == 1 and row["coalesced"] + row["exact"] == 99
            if row["workload"] == "quota":
                assert row["quota_ok"]
        k6 = raw["k6"]
        assert k6["http_reqs"]["rate"] == pytest.approx(row["n"] * 1000 / k6["wall_ms"])
        for name in ("client_ms", "http_req_duration"):
            times = k6[name]
            assert 0 <= times["med"] <= times["p(95)"] <= times["p(99)"] <= times["max"]
        assert len(raw["replicas"]) == row["replicas"]
        issued = [m["requests_total"] for m in raw["replicas"]]
        assert sum(issued) == row["n"]
        assert max(issued) - min(issued) <= 1
        outcomes = ("miss", "bypass", "coalesced", "exact", "semantic", "errors", "expected429")
        assert sum(row[key] for key in outcomes) == row["n"]
        if row["complete"]:
            assert row["generated"] == row["persisted_generations"]
            assert (
                row["gen_usd"]
                == Decimal(row["input_tokens"] + 3 * row["output_tokens"]) / 1_000_000
            )
        else:
            assert row["gen_usd"] is None
        if row["workload"] == "mixed":
            repetitions[row["replicas"], row["variant"], row["warm"]] += 1
        (tmp_path / path.name).write_bytes(data)
    if campaign == "v1":
        assert repetitions == {(n, v, w): 3 for n in (1, 2) for v in "ABCD" for w in (False, True)}
    else:
        assert repetitions == {(2, v, True): 3 for v in "ABCD"}
    report(tmp_path)
    for name in ("runs.csv", "summary.md", *(["queue.svg"] if campaign == "v1" else [])):
        assert (tmp_path / name).read_text(encoding="utf-8") == (source / name).read_text(
            encoding="utf-8"
        )
    with (tmp_path / "runs.csv").open(encoding="utf-8") as stream:
        for item in csv.DictReader(stream):
            if item["workload"] == "mixed":
                assert item["reduction_pct"] and item["saved_usd"]


@pytest.mark.parametrize("campaign", ["prehardening", "instrumented", "hardened"])
def test_hardening_evidence(tmp_path: Path, campaign: str) -> None:
    source = Path(__file__).resolve().parents[2] / "benchmarks/results" / campaign
    paths = sorted(source.glob("*.json"))
    assert paths
    # Use the historical digest after future development changes the runtime.
    # The release command additionally recomputes it from the measured tree.
    protocol = json.loads(paths[0].read_bytes())["config"]["protocol_sha256"]
    with pytest.raises(ValueError, match="mismatch"):
        verify(paths[0], "other")
    sustained: set[tuple[int, int]] = set()
    for path in paths:
        data = path.read_bytes()
        assert b"Bearer " not in data and b"cr_" not in data
        row = verify(path, protocol)
        if campaign == "hardened":
            assert row["complete"] and row["persisted"] == row["n"] and not row["lost"]
            assert row["calls"] == row["persisted_generations"]
            assert not row["negative_hits"] and row["quota_ok"] is not False
            if row["workload"] == "burst" and row["variant"] in ("C", "D"):
                assert row["calls"] == 1 and row["coalesced"] + row["exact"] == 99
            if row["seconds"] == 300 and row["workload"] == "exact" and row["warm"]:
                sustained.add((row["replicas"], row["rep"]))
                assert not row["calls"] and row["exact"] + row["errors"] == row["n"]
        else:
            assert not row["complete"] and row["gen_usd"] is None
            assert row["lost"] > 0 and row["lost"] + row["persisted"] == row["n"]
        (tmp_path / path.name).write_bytes(data)
    if campaign == "hardened":
        assert len(paths) == 96
        assert sustained == {(n, rep) for n in (1, 2) for rep in (1, 2, 3)}
    report(tmp_path)
    for name in ("runs.csv", "summary.md", "queue.svg"):
        if (tmp_path / name).exists():
            assert (tmp_path / name).read_text(encoding="utf-8") == (source / name).read_text(
                encoding="utf-8"
            )
