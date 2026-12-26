import shutil

import pytest

from frontend.scripts.export_benchmarks import ROOT, project


def test_projection_uses_verified_allowlist():
    projection = project(ROOT / "benchmarks/results/hardened")
    assert projection["runs"]
    assert {"mixed", "quota", "burst", "exact", "unique", "paraphrase"} <= {
        row["workload"] for row in projection["runs"]
    }
    assert all(row["complete"] and "replica_n" not in row for row in projection["runs"])
    assert any(row["hit_pct"] is None for row in projection["runs"])
    assert any(row["saved_usd"] is not None for row in projection["runs"])


def test_missing_and_malformed_checkpoints_fail_closed(tmp_path):
    with pytest.raises(ValueError, match="No hardened checkpoints"):
        project(tmp_path)
    source = next((ROOT / "benchmarks/results/hardened").glob("*.json"))
    checkpoint = tmp_path / source.name
    shutil.copyfile(source, checkpoint)
    assert len(project(tmp_path)["runs"]) == 1
    checkpoint.write_text('{"config":', encoding="utf-8")
    with pytest.raises(ValueError, match="Expecting value"):
        project(tmp_path)
