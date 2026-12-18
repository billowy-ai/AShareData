from datetime import date
import json

import pytest

from ashare_data.smoke import run_bounded_real_data_smoke


def test_calendar_smoke_writes_raw_normalized_report_and_rt_evidence(tmp_path):
    rows = [
        {"calendar_date": "2026-12-17", "is_trading_day": "1"},
        {"calendar_date": "2026-12-18", "is_trading_day": "1"},
    ]
    report = run_bounded_real_data_smoke(
        test_id="RT-008", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
        output_dir=tmp_path, fetch_calendar=lambda start, end: rows,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    target = tmp_path / report["run_id"]
    raw = (target / "raw.jsonl").read_text(encoding="utf-8")
    normalized = (target / "normalized.jsonl").read_text(encoding="utf-8")
    evidence = json.loads((target / "evidence.json").read_text(encoding="utf-8"))
    assert '"is_trading_day": "1"' in raw
    assert '"is_open": true' in normalized
    assert evidence["evidence_records"][0]["levels"] == {
        "L1": "passed", "L2": "not_tested", "L3": "not_tested", "L4": "not_tested"
    }
    assert evidence["evidence_records"][0]["test_id"] == "RT-008"


def test_daily_bars_smoke_requires_one_security_and_is_bounded(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        run_bounded_real_data_smoke(
            test_id="RT-018", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
            output_dir=tmp_path, fetch_daily_bars=lambda *args: [],
            provider_version="test", branch="future", commit_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="10 calendar days"):
        run_bounded_real_data_smoke(
            test_id="RT-008", start_date=date(2026, 12, 1), end_date=date(2026, 12, 11),
            output_dir=tmp_path, fetch_calendar=lambda *args: [],
            provider_version="test", branch="future", commit_sha="a" * 40,
        )


def test_smoke_runner_refuses_unregistered_rt_targets(tmp_path):
    with pytest.raises(ValueError, match="not enabled"):
        run_bounded_real_data_smoke(
            test_id="RT-019", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
            output_dir=tmp_path, provider_version="test", branch="future",
            commit_sha="a" * 40,
        )
