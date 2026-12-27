import json
import os
import subprocess
import sys
from pathlib import Path


def test_financial_audit_cli_reconciles_multiple_jsonl_sources(tmp_path):
    root = Path(__file__).resolve().parents[2]
    tq = tmp_path / "tqcenter.jsonl"
    ak = tmp_path / "akshare.jsonl"
    expected = tmp_path / "expected.txt"
    output = tmp_path / "audit.json"
    selected = tmp_path / "selected.jsonl"
    base = {
        "security_code": "600000.SH",
        "report_period": "2025-12-31",
        "statement_type": "income",
        "metric_code": "net_profit",
        "unit": "CNY",
        "currency": "CNY",
        "announcement_date": "2026-03-31",
        "available_at": "2026-03-31T15:59:59+00:00",
        "consolidation_scope": "consolidated",
    }
    tq.write_text(json.dumps({
        **base, "metric_value": "100", "revision_id": "t1",
        "source": "tqcenter", "source_record_id": "tq:t1",
    }) + "\n", encoding="utf-8")
    ak.write_text(json.dumps({
        **base, "metric_value": "100", "revision_id": "a1",
        "source": "akshare", "source_record_id": "ak:a1",
    }) + "\n", encoding="utf-8")
    expected.write_text("600000.SH\n000001.SZ\n", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable, str(root / "scripts/audit_financial_facts.py"),
            "--input", str(tq), "--input", str(ak),
            "--as-of", "2026-05-01T00:00:00+08:00",
            "--expected-security-codes-file", str(expected),
            "--output", str(output), "--selected-output", str(selected),
        ],
        cwd=root, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["selected_fact_count"] == 1
    assert report["selected_facts"][0]["source"] == "tqcenter"
    assert report["selected_facts"][0]["reconciliation_status"] == "cross_checked"
    assert report["unobserved_expected_security_codes"] == ["000001.SZ"]
    selected_rows = [json.loads(line) for line in selected.read_text(encoding="utf-8").splitlines()]
    assert len(selected_rows) == 1
