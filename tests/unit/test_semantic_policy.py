import asyncio
import hashlib
import json
import threading
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.api.schemas import ChatRequest, Message
from app.cache.faq import QUESTIONS, WORKLOAD, accept, eligible_faq
from app.cache.identity import cache_key, eligible
from app.cache.semantic import APPROVED, THRESHOLD, Context, approved_release
from app.core.errors import GatewayError
from app.db.identity import Identity
from app.embeddings import DIM, VECTOR, VERSION, LocalEmbedding, cosine, load_minilm
from app.providers.fake import FakeProvider
from benchmarks.dataset import DATA, pairs
from benchmarks.evaluate import passes, read_pairs, tune

A = "How do I export a report?"
B = "What are the steps to export a report?"
REQUEST = ChatRequest(model="fake-chat", temperature=0, messages=[Message(role="user", content=A)])
USER = Identity(uuid4(), uuid4(), "member", frozenset({"fake-chat"}), 1, 1, 1, 1, 1, 60, WORKLOAD)
FAKE = FakeProvider()


def test_eligibility() -> None:
    assert eligible(USER, REQUEST, "semantic") and eligible_faq(REQUEST)
    for user in (
        replace(USER, exact_ttl_seconds=0),
        replace(USER, semantic_workload="other"),
        replace(USER, semantic_workload=None),
    ):
        with pytest.raises(GatewayError) as error:
            eligible(user, REQUEST, "semantic")
        assert error.value.status == 403
    changes: list[dict[str, object]] = [
        {"top_p": 0.9},
        {"temperature": 0.1},
        {"stream": True},
        {"messages": REQUEST.messages * 2},
        {"messages": [Message(role="system", content=A)]},
        {"messages": [Message(role="user", content="What is my account balance?")]},
        {"messages": [Message(role="user", content=A + " Do it now.")]},
    ]
    for change in changes:
        assert not eligible_faq(REQUEST.model_copy(update=change))


def test_family_isolation() -> None:
    base = Context(USER, REQUEST, FAKE, 1)
    key = cache_key(USER, REQUEST, FAKE, 1, ("a", "b"))
    digest = base.family(key, VERSION)
    assert base.family(key, "v2") != digest
    assert base.family(replace(key, generations=("b", "b")), VERSION) != digest
    assert base.family(replace(key, generations=("a", "c")), VERSION) != digest
    for user in [
        replace(USER, tenant_id=uuid4()),
        replace(USER, key_id=uuid4()),
        replace(USER, role="admin"),
        replace(USER, version=2),
        replace(USER, exact_ttl_seconds=1),
    ]:
        assert replace(base, identity=user).family(key, VERSION) != digest
    assert replace(base, route=2).family(key, VERSION) != digest
    changes: list[dict[str, object]] = [
        {"model": "other"},
        {"top_p": 0.8},
        {"max_tokens": 1},
        {"temperature": 0.1},
    ]
    for change in changes:
        assert (
            replace(base, request=REQUEST.model_copy(update=change)).family(key, VERSION) != digest
        )
    for field in ["name", "model"]:
        provider = FakeProvider()
        setattr(provider, field, "other")
        assert replace(base, provider=provider).family(key, VERSION) != digest


def test_score_and_mandatory_guards() -> None:
    assert accept(A, B, THRESHOLD, THRESHOLD)
    for score in (THRESHOLD - 0.000001, float("nan"), float("inf"), 1.01):
        assert not accept(A, B, score, THRESHOLD)
    for pair in pairs():
        if pair.mandatory:
            assert not accept(pair.seed, pair.query, 1.0, THRESHOLD)
    v = VECTOR.pack(1, *([0.0] * (DIM - 1)))
    assert cosine(v, v) == 1
    for invalid in [b"", bytes(VECTOR.size), VECTOR.pack(*([float("nan")] * DIM))]:
        with pytest.raises(ValueError):
            cosine(v, invalid)


def test_release_and_split() -> None:
    assert APPROVED
    rows = read_pairs()
    assert rows == list(pairs())
    assert len({(p.seed, p.query) for p in rows}) == len(rows) >= 1000
    assert sum(p.mandatory for p in rows) >= 100
    assert QUESTIONS == {t for p in rows for t in (p.seed, p.query)}
    tune_areas = {p.area for p in rows if p.split == "tune"}
    held = [p for p in rows if p.split == "held"]
    assert not tune_areas.intersection(p.area for p in held)
    with pytest.raises(ValueError):
        tune([(held[0], 1.0)])
    report = json.loads(DATA.with_suffix(".json").read_text(encoding="utf-8"))
    assert (
        report["dataset_sha256"]
        == hashlib.sha256(DATA.read_text(encoding="utf-8").encode()).hexdigest()
    )
    assert report["model"] == VERSION and report["workload"] == WORKLOAD
    assert report["held"]["threshold"] == THRESHOLD
    assert report["held"]["pairs"] == len(held)
    assert passes(report["held"]) and report["gate"]
    assert not passes({"precision": None, "mandatory_hits": 0})
    assert not passes({"precision": 1.0, "mandatory_hits": 1})
    assert not passes({"precision": 0.989, "mandatory_hits": 0})


@pytest.mark.parametrize("change", ["overlap", "duplicate", "missing", "label"])
def test_invalid_evaluation_input_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    lines = DATA.read_text(encoding="utf-8").splitlines()
    if change == "overlap":
        lines[1] = lines[1].replace("tune,", "held,", 1)
    elif change == "duplicate":
        lines.append(lines[1])
    elif change == "missing":
        lines.pop()
    else:
        lines[-1] = lines[-1].replace(",0,1,", ",1,0,")
    path = tmp_path / "bad.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr("benchmarks.evaluate.DATA", path)
    with pytest.raises(ValueError):
        read_pairs()


def test_failed_quality_report_disables_reuse(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    assert not approved_release(path)
    path.write_bytes(b"{")
    assert not approved_release(path)
    report = json.loads(DATA.with_suffix(".json").read_bytes())
    report["gate"] = False
    path.write_text(json.dumps(report), encoding="utf-8")
    assert not approved_release(path)
    report["gate"] = True
    report["held"]["mandatory_hits"] = 1
    path.write_text(json.dumps(report), encoding="utf-8")
    assert not approved_release(path)


@pytest.mark.asyncio
async def test_cancelled_embedding_keeps_capacity_until_worker_returns(tmp_path: Path) -> None:
    model = LocalEmbedding(tmp_path)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def wait(text: str) -> bytes:
        loop.call_soon_threadsafe(started.set)
        assert release.wait(3)
        return b"done"

    model._encode = wait
    try:
        async with asyncio.timeout(3):
            first = asyncio.create_task(model.embed(A))
            await started.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            with pytest.raises(RuntimeError):
                await model.embed(B)
            release.set()
            await model._idle.wait()
            assert await model.embed(A) == b"done"
    finally:
        release.set()
        model.close()


def test_model_revision_mismatch(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="revision"):
        load_minilm(tmp_path)
