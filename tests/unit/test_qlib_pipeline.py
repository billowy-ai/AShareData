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
        financial_manifest=None,
        shareholder_activity_manifest=None,
        pledge_manifest=None,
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
    assert order == ["plan", "prepare", "lifecycle-audit", "export", "convert", "readback", "finalize"]
    assert "adjustment-audit" not in commands
    assert outputs["prepare"][0].name == "security_lifecycle.jsonl"
    # Human-reviewed evidence templates are intentionally not hashed as outputs.
    assert all("evidence" not in path.name for path in outputs["prepare"])
    assert "--adjustment-manifest" not in commands["prepare"]


def test_qfq_pipeline_audits_adjustment_before_export(tmp_path):
    order, commands, outputs = _commands(_args(tmp_path, price_mode="qfq"), tmp_path / "run")
    assert order == [
        "plan", "prepare", "lifecycle-audit", "adjustment-audit",
        "export", "convert", "readback", "finalize",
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


def test_pit_audit_is_opt_in_and_does_not_block_price_only_pipeline(tmp_path):
    args = _args(tmp_path)
    order, commands, outputs = _commands(args, tmp_path / "run")
    assert "pit-audit" not in order
    assert "pit-audit" not in commands
    assert "pit-audit" not in outputs


def test_pit_audit_is_inserted_only_when_pit_manifests_are_supplied(tmp_path):
    args = _args(tmp_path)
    args.financial_manifest = "financial-1"
    args.pledge_manifest = "pledge-1"
    order, commands, outputs = _commands(args, tmp_path / "run")
    assert order == [
        "plan", "prepare", "lifecycle-audit", "pit-audit",
        "export", "convert", "readback", "finalize",
    ]
    assert "--financial-manifest" in commands["pit-audit"]
    assert "--pledge-manifest" in commands["pit-audit"]
    assert outputs["pit-audit"][0].name == "pit-inputs.json"


def test_pit_manifest_ids_are_part_of_resume_fingerprint(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.build_qlib_research_dataset import run_pipeline

    monkeypatch.setattr(
        "scripts.build_qlib_research_dataset.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1),
    )
    args = _args(tmp_path)
    args.run_dir = tmp_path / "run"
    args.phase = "plan"
    args.financial_manifest = "financial-1"
    with pytest.raises(SystemExit):
        run_pipeline(args)
    state = __import__("json").loads((args.run_dir / "pipeline-state.json").read_text())
    args.financial_manifest = "financial-2"
    with pytest.raises(ValueError, match="inputs changed"):
        run_pipeline(args)


def test_qfq_pipeline_places_optional_pit_audit_after_adjustment_audit(tmp_path):
    args = _args(tmp_path, price_mode="qfq")
    args.financial_manifest = "financial-1"
    order, commands, outputs = _commands(args, tmp_path / "run")
    assert order == [
        "plan", "prepare", "lifecycle-audit", "adjustment-audit",
        "pit-audit", "export", "convert", "readback", "finalize",
    ]
    assert commands["pit-audit"][1] == "scripts/audit_qlib_pit_inputs.py"
    assert outputs["pit-audit"][0].name == "pit-inputs.json"


def _write_json(path, value):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _artifact_record(path):
    import hashlib
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("fixture", encoding="utf-8")
    return {
        "path": str(path.resolve()),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_release_manifest_requires_all_artifact_hashes_and_provider_readback(tmp_path):
    import hashlib
    import json
    from scripts.finalize_qlib_research_dataset import build_release_manifest

    run = tmp_path / "run"
    audits = run / "audits"
    coverage = _write_json(tmp_path / "coverage.json", {"status": "complete"})
    lifecycle = _write_json(audits / "lifecycle-coverage.json", {
        "status": "complete", "source_manifest_ids": ["lifecycle-1"],
        "catalog_verified_source_manifests": [{"manifest_id": "lifecycle-1"}],
    })
    export = _write_json(run / "csv" / "qlib_export_manifest.json", {
        "format": "qlib_csv", "price_mode": "raw", "start_date": "2020-01-01",
        "end_date": "2020-01-02", "symbols": 1, "rows": 2,
        "stock_daily_manifest_id": "daily-1",
        "coverage_audit_sha256": hashlib.sha256(coverage.read_bytes()).hexdigest(),
        "lifecycle_audit_sha256": hashlib.sha256(lifecycle.read_bytes()).hexdigest(),
    })
    conversion = _write_json(run / "bin" / "asharedata_conversion_manifest.json", {
        "status": "completed", "input_audit": {"instrument_count": 1, "row_count": 2, "calendar_date_count": 2},
        "output_audit": {"feature_bin_count": 7, "instrument_rows": 1, "calendar_rows": 2,
                         "feature_files": [{} for _ in range(7)]},
    })
    readback = _write_json(run / "bin" / "qlib_provider_readback.json", {
        "status": "passed", "instrument_count": 1, "row_count": 2,
        "fields": ["open", "high", "low", "close", "volume", "money", "factor"],
    })
    phase_files = {
        "plan": [run / "plan" / "plan.json"],
        "prepare": [run / "audit-inputs" / "security_lifecycle.jsonl"],
        "lifecycle-audit": [lifecycle],
        "export": [export],
        "convert": [conversion],
        "readback": [readback],
    }
    records = {}
    for phase, paths in phase_files.items():
        records[phase] = {"outputs": {path.name: _artifact_record(path) for path in paths}}
    state_path = _write_json(run / "pipeline-state.json", {
        "completed_phases": list(phase_files),
        "phase_records": records,
        "config_fingerprint": "fingerprint",
        "input_config": {
            "price_mode": "raw",
            "stock_daily_manifest": "daily-1",
            "coverage_audit_json": str(coverage.resolve()),
            "coverage_audit_sha256": hashlib.sha256(coverage.read_bytes()).hexdigest(),
            "financial_manifest": None,
            "shareholder_activity_manifest": None,
            "pledge_manifest": None,
        },
    })

    manifest = build_release_manifest(run, state_path, run / "research_dataset_manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["manifest_version"] == "1.2.0"
    assert manifest["artifact_path_format"] == "run_dir_relative_posix"
    assert all(not Path(item["path"]).is_absolute() for item in manifest["artifacts"])
    assert manifest["dataset_type"] == "qlib_daily_price_provider"
    assert manifest["dataset_summary"]["instrument_count"] == 1
    assert manifest["audit_summary"]["point_in_time_inputs"] is None
    coverage_record = manifest["audit_summary"]["market_daily_coverage"]
    assert coverage_record["path"] == "audits/market-daily-coverage.json"
    assert coverage_record["sha256"] == coverage_record["source_sha256"]
    packaged_coverage = run / coverage_record["path"]
    assert packaged_coverage.read_bytes() == coverage.read_bytes()
    assert any(item["path"] == coverage_record["path"] for item in manifest["artifacts"])
    assert manifest["source_lineage"]["stock_daily_preferred"]["manifest_id"] == "daily-1"


def test_release_manifest_rejects_modified_phase_artifact(tmp_path):
    from scripts.finalize_qlib_research_dataset import _verify_phase_outputs

    artifact = tmp_path / "plan.json"
    artifact.write_text("original", encoding="utf-8")
    import hashlib
    state = {
        "completed_phases": ["plan"],
        "phase_records": {"plan": {"outputs": {
            "plan.json": {"path": str(artifact), "sha256": hashlib.sha256(b"original").hexdigest()}
        }}},
    }
    artifact.write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity check failed"):
        _verify_phase_outputs(state, ["plan"], tmp_path)


def test_release_manifest_rejects_readback_count_mismatch(tmp_path):
    import hashlib
    from scripts.finalize_qlib_research_dataset import build_release_manifest

    run = tmp_path / "run"
    audits = run / "audits"
    coverage = _write_json(tmp_path / "coverage.json", {"status": "complete"})
    lifecycle = _write_json(audits / "lifecycle-coverage.json", {
        "status": "complete", "source_manifest_ids": ["lifecycle-1"],
        "catalog_verified_source_manifests": [{"manifest_id": "lifecycle-1"}],
    })
    _write_json(run / "csv" / "qlib_export_manifest.json", {
        "format": "qlib_csv", "price_mode": "raw", "symbols": 2, "rows": 4,
        "stock_daily_manifest_id": "daily-1",
        "coverage_audit_sha256": hashlib.sha256(coverage.read_bytes()).hexdigest(),
        "lifecycle_audit_sha256": hashlib.sha256(lifecycle.read_bytes()).hexdigest(),
    })
    _write_json(run / "bin" / "asharedata_conversion_manifest.json", {
        "status": "completed",
        "input_audit": {"instrument_count": 2, "row_count": 4, "calendar_date_count": 2},
        "output_audit": {"instrument_rows": 2, "calendar_rows": 2,
                         "feature_bin_count": 14, "feature_files": [{} for _ in range(14)]},
    })
    _write_json(run / "bin" / "qlib_provider_readback.json", {
        "status": "passed", "instrument_count": 2, "row_count": 3,
        "fields": ["open", "high", "low", "close", "volume", "money", "factor"],
    })
    phase_files = {
        "plan": [run / "plan" / "plan.json"],
        "prepare": [run / "audit-inputs" / "security_lifecycle.jsonl"],
        "lifecycle-audit": [lifecycle],
        "export": [run / "csv" / "qlib_export_manifest.json"],
        "convert": [run / "bin" / "asharedata_conversion_manifest.json"],
        "readback": [run / "bin" / "qlib_provider_readback.json"],
    }
    records = {
        phase: {"outputs": {p.name: _artifact_record(p) for p in ps}}
        for phase, ps in phase_files.items()
    }
    state_path = _write_json(run / "pipeline-state.json", {
        "completed_phases": list(phase_files), "phase_records": records,
        "config_fingerprint": "f", "input_config": {
            "price_mode": "raw", "stock_daily_manifest": "daily-1",
            "coverage_audit_json": str(coverage.resolve()),
            "coverage_audit_sha256": hashlib.sha256(coverage.read_bytes()).hexdigest(),
        },
    })
    with pytest.raises(ValueError, match="readback counts"):
        build_release_manifest(run, state_path, run / "research_dataset_manifest.json")


def test_release_manifest_rejects_phase_artifact_outside_run_directory(tmp_path):
    from scripts.finalize_qlib_research_dataset import _verify_phase_outputs
    external = tmp_path / "outside.json"
    external.write_text("outside", encoding="utf-8")
    import hashlib
    state = {"completed_phases": ["plan"], "phase_records": {"plan": {"outputs": {
        "outside.json": {"path": str(external), "sha256": hashlib.sha256(b"outside").hexdigest()}
    }}}}
    with pytest.raises(ValueError, match="escapes the run directory"):
        _verify_phase_outputs(state, ["plan"], tmp_path / "run")


def test_convert_phase_records_same_named_bins_for_each_instrument(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from scripts.build_qlib_research_dataset import _execute_phase

    run = tmp_path / "run"
    bin_dir = run / "bin"
    manifest = bin_dir / "asharedata_conversion_manifest.json"
    files = [
        "features/SH600000/open.day.bin",
        "features/SZ000001/open.day.bin",
    ]

    def fake_convert(*args, **kwargs):
        for relative in files:
            target = bin_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(relative.encode())
        (bin_dir / "calendars").mkdir(parents=True)
        (bin_dir / "instruments").mkdir(parents=True)
        (bin_dir / "calendars" / "day.txt").write_text("2020-01-01\\n", encoding="utf-8")
        (bin_dir / "instruments" / "all.txt").write_text("SH600000\\nSZ000001\\n", encoding="utf-8")
        manifest.write_text(json.dumps({
            "output_audit": {"feature_files": [{"file": name} for name in files]}
        }), encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("scripts.build_qlib_research_dataset.subprocess.run", fake_convert)
    state = {"completed_phases": [], "phase_records": {}}
    _execute_phase(
        "convert", ["python", "convert"], [manifest], cwd=tmp_path,
        state=state, state_path=run / "pipeline-state.json",
    )
    outputs = state["phase_records"]["convert"]["outputs"]
    assert len(outputs) == 5
    assert any("SH600000/open.day.bin" in label for label in outputs)
    assert any("SZ000001/open.day.bin" in label for label in outputs)



def test_release_manifest_rejects_output_outside_run_directory(tmp_path):
    from scripts.finalize_qlib_research_dataset import build_release_manifest

    run = tmp_path / "run"
    state = _write_json(run / "pipeline-state.json", {
        "completed_phases": [],
        "phase_records": {},
        "input_config": {},
    })
    with pytest.raises(ValueError, match="release manifest path must be inside"):
        build_release_manifest(run, state, tmp_path / "outside.json")


def test_coverage_audit_snapshot_is_immutable_and_rejects_symlink_paths(tmp_path):
    import hashlib
    from scripts.finalize_qlib_research_dataset import _package_coverage_audit

    run = tmp_path / "run"
    source = _write_json(tmp_path / "coverage.json", {"status": "complete"})
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    snapshot, record = _package_coverage_audit(run, source, digest)
    assert snapshot.read_bytes() == source.read_bytes()
    assert record["path"] == "audits/market-daily-coverage.json"

    snapshot.write_text('{"status":"tampered"}', encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot was modified"):
        _package_coverage_audit(run, source, digest)


def test_coverage_audit_snapshot_rejects_symlink_source(tmp_path):
    import hashlib
    from scripts.finalize_qlib_research_dataset import _package_coverage_audit

    real_source = _write_json(tmp_path / "real-coverage.json", {"status": "complete"})
    link = tmp_path / "coverage-link.json"
    try:
        link.symlink_to(real_source)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    digest = hashlib.sha256(real_source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="symlink path component"):
        _package_coverage_audit(tmp_path / "run", link, digest)


def test_release_manifest_rejects_symlink_phase_output(tmp_path):
    import hashlib
    from scripts.finalize_qlib_research_dataset import _verify_phase_outputs

    run = tmp_path / "run"
    run.mkdir()
    target = run / "real.json"
    target.write_text("inside", encoding="utf-8")
    alias = run / "alias.json"
    try:
        alias.symlink_to(target.name)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    state = {
        "completed_phases": ["plan"],
        "phase_records": {"plan": {"outputs": {
            "alias": {"path": str(alias), "sha256": hashlib.sha256(b"inside").hexdigest()}
        }}},
    }
    with pytest.raises(ValueError, match="symlink path component"):
        _verify_phase_outputs(state, ["plan"], run)


def test_pipeline_rejects_symlinked_market_coverage_input(tmp_path):
    from scripts.build_qlib_research_dataset import run_pipeline

    args = _args(tmp_path)
    real = args.coverage_audit_json
    link = tmp_path / "coverage-link.json"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    args.coverage_audit_json = link
    args.run_dir = tmp_path / "run"
    with pytest.raises(ValueError, match="symlink path component"):
        run_pipeline(args)


def test_pipeline_checkpoint_rejects_symlinked_phase_output(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.build_qlib_research_dataset import _execute_phase

    run = tmp_path / "run"
    run.mkdir()
    target = run / "real.json"
    target.write_text("inside", encoding="utf-8")
    alias = run / "alias.json"
    try:
        alias.symlink_to(target.name)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    monkeypatch.setattr(
        "scripts.build_qlib_research_dataset.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0),
    )
    state = {"completed_phases": [], "phase_records": {}}
    with pytest.raises(ValueError, match="symlink path component"):
        _execute_phase(
            "plan", ["python", "plan"], [alias], cwd=tmp_path,
            state=state, state_path=run / "pipeline-state.json",
        )


def test_pipeline_resume_rejects_partial_phase_output(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.build_qlib_research_dataset import _execute_phase

    run = tmp_path / "run"
    output = run / "plan" / "qlib_export_plan.json"
    calls = {"count": 0}

    def partial_failure(*args, **kwargs):
        calls["count"] += 1
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text('{"partial": true}', encoding="utf-8")
        return SimpleNamespace(returncode=2)

    monkeypatch.setattr("scripts.build_qlib_research_dataset.subprocess.run", partial_failure)
    state = {"completed_phases": [], "phase_records": {}}
    state_path = run / "pipeline-state.json"
    with pytest.raises(SystemExit):
        _execute_phase("plan", ["python", "plan"], [output], cwd=tmp_path,
                       state=state, state_path=state_path)
    with pytest.raises(ValueError, match="pre-existing output.*new run directory"):
        _execute_phase("plan", ["python", "plan"], [output], cwd=tmp_path,
                       state=state, state_path=state_path)
    assert calls["count"] == 1


def test_pipeline_resume_rejects_partial_csv_directory(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.build_qlib_research_dataset import _execute_phase

    run = tmp_path / "run"
    csv_dir = run / "csv"
    manifest = csv_dir / "qlib_export_manifest.json"
    calls = {"count": 0}

    def partial_failure(*args, **kwargs):
        calls["count"] += 1
        csv_dir.mkdir(parents=True, exist_ok=True)
        (csv_dir / "SH600000.csv").write_text("partial", encoding="utf-8")
        return SimpleNamespace(returncode=2)

    monkeypatch.setattr("scripts.build_qlib_research_dataset.subprocess.run", partial_failure)
    state = {"completed_phases": [], "phase_records": {}}
    state_path = run / "pipeline-state.json"
    with pytest.raises(SystemExit):
        _execute_phase("export", ["python", "export"], [manifest], cwd=tmp_path,
                       state=state, state_path=state_path)
    with pytest.raises(ValueError, match="files in its output directory.*new run directory"):
        _execute_phase("export", ["python", "export"], [manifest], cwd=tmp_path,
                       state=state, state_path=state_path)
    assert calls["count"] == 1
