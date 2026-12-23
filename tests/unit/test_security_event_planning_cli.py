import json
import os
import subprocess
import sys
from pathlib import Path


def test_security_event_plan_cli_writes_bounded_plan(tmp_path):
    root = Path(__file__).resolve().parents[2]
    codes = tmp_path / "codes.txt"
    output = tmp_path / "plan.json"
    codes.write_text("600000.sh\n000001.sz # comment\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable, str(root / "scripts/plan_security_event_announcements.py"),
            "--security-codes-file", str(codes),
            "--start-date", "2026-01-01", "--end-date", "2026-01-10",
            "--categories", "风险提示",
            "--output", str(output),
        ],
        cwd=root, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    plan = json.loads(output.read_text(encoding="utf-8"))
    assert plan["security_count"] == 2
    assert plan["window_count"] == 2
    assert plan["request_count"] == 4
    assert plan["execution_status"] == "not_executed"
