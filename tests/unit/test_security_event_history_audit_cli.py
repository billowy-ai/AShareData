import json
import subprocess
import sys
from pathlib import Path


def test_audit_cli_reads_jsonl_and_writes_report(tmp_path):
    root = Path(__file__).resolve().parents[2]
    source = tmp_path / "events.jsonl"
    output = tmp_path / "audit.json"
    expected = tmp_path / "expected.txt"
    source.write_text(json.dumps({
        "event_id": "e1",
        "security_code": "600000.SH",
        "event_type": "risk_warning_applied",
        "event_subtype": "ST",
        "announcement_date": "2026-01-02",
        "announced_at": "2026-01-02T01:00:00+00:00",
        "effective_date": "2026-01-05",
        "end_date": None,
        "source_record_id": "cninfo:1",
    }) + "\n", encoding="utf-8")
    expected.write_text("600000.SH\n000001.SZ\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable, str(root / "scripts" / "audit_security_event_history.py"),
            "--input", str(source), "--expected-security-codes-file", str(expected),
            "--output", str(output),
        ],
        cwd=root, capture_output=True, text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(root / "src")},
    )

    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["row_count"] == 1
    assert report["coverage_complete"] is False
    assert report["unobserved_expected_security_codes"] == ["000001.SZ"]
    assert report["risk_warning_intervals"][0]["state"] == "ST"
