from __future__ import annotations

import json
from pathlib import Path

from scripts.audit_daily_bar_backfill import audit_daily_bar_backfill


def _coverage_report(*, missing_dates, calendar=True, suspension=True):
    missing = len(missing_dates)
    observed = 2 - missing
    return {
        "calendar_baseline_complete": calendar,
        "suspension_events_complete": suspension,
        "sources": {
            "tqcenter": {
                "expected_rows": 2,
                "observed_rows": observed,
                "missing_rows": missing,
                "out_of_scope_rows": 0,
                "security_coverage": [{
                    "security_code": "600000.SH",
                    "expected_rows": 2,
                    "observed_rows": observed,
                    "missing_rows": missing,
                    "out_of_scope_rows": 0,
                    "missing_trade_dates": missing_dates,
                }],
            }
        },
        "preferred_conflict_rows": 0,
    }


def _write_json(path: Path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def _plan(tmp_path):
    report_path = tmp_path / "before.json"
    _write_json(report_path, _coverage_report(missing_dates=["2024-01-03"]))
    from scripts.plan_daily_bar_backfill import build_daily_bar_backfill_plan
    plan = build_daily_bar_backfill_plan(report_path)
    plan_path = tmp_path / "plan.json"
    _write_json(plan_path, plan)
    return plan_path


def test_backfill_audit_reports_resolved_exact_gap(tmp_path):
    plan_path = _plan(tmp_path)
    after_path = tmp_path / "after.json"
    _write_json(after_path, _coverage_report(missing_dates=[]))

    result = audit_daily_bar_backfill(plan_path, after_path)

    assert result["status"] == "resolved"
    assert result["resolved_date_count"] == 1
    assert result["remaining_original_missing_date_count"] == 0
    assert result["entities"][0]["status"] == "resolved"
    assert result["execution"]["performed"] is False


def test_backfill_audit_reports_partial_and_new_gaps(tmp_path):
    plan_path = _plan(tmp_path)
    after_path = tmp_path / "after.json"
    # The original missing date is still absent, and a second date has become
    # missing. The changed report remains internally count-consistent.
    payload = _coverage_report(missing_dates=["2024-01-03", "2024-01-04"])
    payload["sources"]["tqcenter"]["expected_rows"] = 3
    payload["sources"]["tqcenter"]["observed_rows"] = 1
    item = payload["sources"]["tqcenter"]["security_coverage"][0]
    item["expected_rows"] = 3
    item["observed_rows"] = 1
    item["missing_rows"] = 2
    item["missing_trade_dates"] = ["2024-01-03", "2024-01-04"]
    after_path.write_text(json.dumps(payload), encoding="utf-8")

    result = audit_daily_bar_backfill(plan_path, after_path)

    assert result["status"] == "partial"
    assert result["remaining_original_missing_date_count"] == 1
    assert result["new_missing_date_count"] == 1


def test_backfill_audit_rejects_unverified_baseline(tmp_path):
    plan_path = _plan(tmp_path)
    after_path = tmp_path / "after.json"
    _write_json(after_path, _coverage_report(missing_dates=[], suspension=False))

    try:
        audit_daily_bar_backfill(plan_path, after_path)
    except ValueError as exc:
        assert "suspension baseline" in str(exc)
    else:
        raise AssertionError("unverified suspension baseline must be rejected")


def test_backfill_audit_rejects_tampered_plan_date_ranges(tmp_path):
    plan_path = _plan(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["tasks"][0]["date_ranges"] = [{"start_date": "2024-01-03", "end_date": "2024-01-04"}]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    after_path = tmp_path / "after.json"
    _write_json(after_path, _coverage_report(missing_dates=[]))

    try:
        audit_daily_bar_backfill(plan_path, after_path)
    except ValueError as exc:
        assert "date_ranges do not match" in str(exc)
    else:
        raise AssertionError("tampered date ranges must be rejected")


def test_backfill_audit_rejects_tampered_plan_summary(tmp_path):
    plan_path = _plan(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["missing_date_count"] = 99
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    after_path = tmp_path / "after.json"
    _write_json(after_path, _coverage_report(missing_dates=[]))

    try:
        audit_daily_bar_backfill(plan_path, after_path)
    except ValueError as exc:
        assert "missing_date_count" in str(exc)
    else:
        raise AssertionError("tampered plan summary must be rejected")


def test_backfill_audit_does_not_mark_conflicted_result_resolved(tmp_path):
    plan_path = _plan(tmp_path)
    after_path = tmp_path / "after.json"
    payload = _coverage_report(missing_dates=[])
    payload["preferred_conflict_rows"] = 2
    _write_json(after_path, payload)

    result = audit_daily_bar_backfill(plan_path, after_path)

    assert result["status"] == "source_conflict"
    assert result["resolved_date_count"] == 1
    assert result["preferred_conflict_rows"] == 2
