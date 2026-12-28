import json
import shutil
from pathlib import Path

import pytest

from frontend.scripts.export_benchmarks import ROOT, project


def test_projection_uses_verified_allowlist() -> None:
    projection = project(ROOT / "benchmarks/results/hardened")
    assert projection["runs"]
    assert {"mixed", "quota", "burst", "exact", "unique", "paraphrase"} <= {
        row["workload"] for row in projection["runs"]
    }
    assert all(row["complete"] and "replica_n" not in row for row in projection["runs"])
    assert any(row["hit_pct"] is None for row in projection["runs"])
    assert any(row["saved_usd"] is not None for row in projection["runs"])


def test_missing_and_malformed_checkpoints_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No hardened checkpoints"):
        project(tmp_path)
    source = next((ROOT / "benchmarks/results/hardened").glob("*.json"))
    checkpoint = tmp_path / source.name
    shutil.copyfile(source, checkpoint)
    assert len(project(tmp_path)["runs"]) == 1
    checkpoint.write_text('{"config":', encoding="utf-8")
    with pytest.raises(ValueError, match="Expecting value"):
        project(tmp_path)


@pytest.mark.parametrize("value", [{"unexpected": "private-marker"}, "private-marker", -1])
def test_projection_rejects_invalid_client_metrics(tmp_path: Path, value: object) -> None:
    source = next((ROOT / "benchmarks/results/hardened").glob("*.json"))
    raw = json.loads(source.read_bytes())
    raw["k6"]["client_ms"]["med"] = value
    (tmp_path / source.name).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="client_p50"):
        project(tmp_path)


def test_historical_campaign_rejects_plausible_latency_edit(tmp_path: Path) -> None:
    for source in (ROOT / "benchmarks/results/hardened").glob("*.json"):
        shutil.copyfile(source, tmp_path / source.name)
    checkpoint = next(tmp_path.glob("*.json"))
    raw = json.loads(checkpoint.read_bytes())
    raw["k6"]["client_ms"]["med"] += 0.01
    checkpoint.write_text(json.dumps(raw, indent=1) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Historical checkpoint contents"):
        project(tmp_path)
