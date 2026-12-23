import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace


def load_batch_cli():
    root = Path(__file__).resolve().parents[2]
    path = root / "scripts" / "collect_financial_facts_batch.py"
    spec = importlib.util.spec_from_file_location("collect_financial_facts_batch_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_financial_batch_cli_checkpoints_batches_and_resumes_without_repeating_successes(
    tmp_path, monkeypatch,
):
    module = load_batch_cli()
    codes = tmp_path / "codes.txt"
    field_map = tmp_path / "field-map.yaml"
    checkpoint = tmp_path / "checkpoint.json"
    codes.write_text("600000.SH\n000001.SZ\n300001.SZ\n", encoding="utf-8")
    field_map.write_text("field_map_version: fixture\nfields: {}\n", encoding="utf-8")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"status": "completed", "fact_count": 1}),
            stderr="",
        )

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", [
        "collect_financial_facts_batch.py",
        "--source", "tqcenter", "--security-codes-file", str(codes),
        "--fields", "FN1", "--field-map", str(field_map),
        "--start-date", "2025-01-01", "--end-date", "2025-12-31",
        "--run-id-prefix", "financial-test", "--checkpoint", str(checkpoint),
        "--batch-size", "2",
    ])

    assert module.main() == 0
    assert len(calls) == 2
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["completed_security_codes"] == ["000001.SZ", "300001.SZ", "600000.SH"]
    assert len(saved["completed_batches"]) == 2

    monkeypatch.setattr(sys, "argv", [
        "collect_financial_facts_batch.py",
        "--source", "tqcenter", "--security-codes-file", str(codes),
        "--fields", "FN1", "--field-map", str(field_map),
        "--start-date", "2025-01-01", "--end-date", "2025-12-31",
        "--run-id-prefix", "financial-test", "--checkpoint", str(checkpoint),
        "--batch-size", "2", "--resume",
    ])
    assert module.main() == 0
    assert len(calls) == 2


def test_financial_batch_cli_stops_and_persists_failed_batch(tmp_path, monkeypatch):
    module = load_batch_cli()
    codes = tmp_path / "codes.txt"
    field_map = tmp_path / "field-map.yaml"
    checkpoint = tmp_path / "checkpoint.json"
    codes.write_text("600000.SH\n", encoding="utf-8")
    field_map.write_text("field_map_version: fixture\nfields: {}\n", encoding="utf-8")
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=1, stdout="", stderr="fixture provider failure",
    ))
    monkeypatch.setattr(sys, "argv", [
        "collect_financial_facts_batch.py",
        "--source", "tqcenter", "--security-codes-file", str(codes),
        "--fields", "FN1", "--field-map", str(field_map),
        "--start-date", "2025-01-01", "--end-date", "2025-12-31",
        "--run-id-prefix", "financial-fail", "--checkpoint", str(checkpoint),
    ])

    assert module.main() == 2
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["failed_batch"]["error"] == "fixture provider failure"
    assert saved["completed_batches"] == []
