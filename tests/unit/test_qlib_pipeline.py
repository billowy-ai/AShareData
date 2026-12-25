from argparse import Namespace
from pathlib import Path

import pytest

from scripts.build_qlib_research_dataset import (
    _commands,
    _load_state,
    _verify_record,
    _write_state,
)


def _args(tmp_path, *, price_mode="raw"):
    coverage = tmp_path / "coverage.json"
    coverage.write_text("{}", encoding="utf-8")
    qlib = tmp_path / "qlib"
    return Namespace(
        stock_daily_manifest="daily-1",
        lifecycle_events_manifest="lifecycle-1",
        adjustment_manifest="adjustment-1" if price_mode == "qfq" else None,
        price_mode=price_mode,
        coverage_audit_json=coverage,
        start_date="2020-01-01",
        end_date="2026-12-31",
        allow_conflicts=False,
        catalog_path=tmp_path / "catalog.duckdb",
        data_root=tmp_path / "data",
        schema_registry=tmp_path / "registry.yaml",
        manifest_root=tmp_path / "manifests",
        qlib_root=qlib,
        python="python",
        code_version="test-build",
    )


def test_pipeline_state_rejects_changed_input_fingerprint(tmp_path):
    state_path = tmp_path / "pipeline-state.json"
    state = _load_state(state_path, "fingerprint-a")
    _write_state(state_path, state)

    with pytest.raises(ValueError, match="inputs changed"):
        _load_state(state_path, "fingerprint-b")


def test_pipeline_completed_phase_requires_unchanged_output(tmp_path):
    artifact = tmp_path / "artifact.json"
    artifact.write_text('{"ok": true}', encoding="utf-8")
    record = {
        "outputs": {
            artifact.name: {
                "path": str(artifact.resolve()),
                "sha256": __import__("hashlib").sha256(artifact.read_bytes()).hexdigest(),
            }
        }
    }
    _verify_record(record)

    artifact.write_text('{"ok": false}', encoding="utf-8")
    with pytest.raises(ValueError, match="changed or missing"):
        _verify_record(record)


def test_raw_pipeline_orders_phases_and_omits_adjustment_audit(tmp_path):
    order, commands, outputs = _commands(_args(tmp_path), tmp_path / "run")
    assert order == ["plan", "prepare", "lifecycle-audit", "export", "convert", "readback"]
    assert "adjustment-audit" not in commands
    assert outputs["prepare"][0].name == "security_lifecycle.jsonl"
    # Human-reviewed evidence templates are intentionally not hashed as outputs.
    assert all("evidence" not in path.name for path in outputs["prepare"])
    assert "--adjustment-manifest" not in commands["prepare"]


def test_qfq_pipeline_audits_adjustment_before_export(tmp_path):
    order, commands, outputs = _commands(_args(tmp_path, price_mode="qfq"), tmp_path / "run")
    assert order == [
        "plan", "prepare", "lifecycle-audit", "adjustment-audit",
        "export", "convert", "readback",
    ]
    assert "adjustment_factors.jsonl" in [path.name for path in outputs["prepare"]]
    assert "--adjustment-audit-json" in commands["export"]
    assert "--factor-coverage-verified" in commands["export"]


def test_pipeline_resume_requires_completed_prerequisites(tmp_path):
    from scripts.build_qlib_research_dataset import run_pipeline

    args = _args(tmp_path)
    args.run_dir = tmp_path / "run"
    args.phase = "export"
    args.python = "python"

    with pytest.raises(ValueError, match="prerequisite phases are incomplete"):
        run_pipeline(args)
