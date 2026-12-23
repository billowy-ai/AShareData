import json
from pathlib import Path

import pytest

from scripts.plan_daily_bar_backfill import build_daily_bar_backfill_plan


def _report(path: Path, *, calendar=True, suspension=True):
    payload = {
        "calendar_baseline_complete": calendar,
        "suspension_events_complete": suspension,
        "sources": {
            "tqcenter": {
                "expected_rows": 4, "observed_rows": 2, "missing_rows": 2,
                "out_of_scope_rows": 0,
                "security_coverage": [
                    {"security_code": "600000.SH", "expected_rows": 3,
                     "observed_rows": 1, "missing_rows": 2, "out_of_scope_rows": 0,
                     "missing_trade_dates": ["2026-01-06", "2026-01-08"]},
                    {"security_code": "000001.SZ", "expected_rows": 1,
                     "observed_rows": 1, "missing_rows": 0, "out_of_scope_rows": 0,
                     "missing_trade_dates": []},
                ],
            },
            "akshare": {
                "expected_rows": 4, "observed_rows": 3, "missing_rows": 1,
                "out_of_scope_rows": 0,
                "security_coverage": [
                    {"security_code": "600000.SH", "expected_rows": 3,
                     "observed_rows": 2, "missing_rows": 1, "out_of_scope_rows": 0,
                     "missing_trade_dates": ["2026-01-08"]},
                    {"security_code": "000001.SZ", "expected_rows": 1,
                     "observed_rows": 1, "missing_rows": 0,
                     "missing_trade_dates": []},
                ],
            },
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_backfill_plan_preserves_exact_dates_and_tqcenter_first_priority(tmp_path):
    path = _report(tmp_path / "coverage.json")
    plan = build_daily_bar_backfill_plan(path)
    assert plan["status"] == "review_required"
    assert plan["task_count"] == 1
    task = plan["tasks"][0]
    assert task["security_code"] == "600000.SH"
    assert task["preferred_source"] == "tqcenter"
    assert task["fallback_sources"] == ["akshare"]
    assert task["missing_dates"] == ["2026-01-06", "2026-01-08"]
    assert task["date_ranges"] == [
        {"start_date": "2026-01-06", "end_date": "2026-01-06"},
        {"start_date": "2026-01-08", "end_date": "2026-01-08"},
    ]
    assert plan["execution"]["performed"] is False
    assert len(plan["input_report_sha256"]) == 64


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"calendar": False}, "calendar baseline"),
        ({"suspension": False}, "suspension baseline"),
    ],
)
def test_backfill_plan_refuses_unverified_baselines(tmp_path, kwargs, message):
    with pytest.raises(ValueError, match=message):
        build_daily_bar_backfill_plan(_report(tmp_path / "coverage.json", **kwargs))


def test_backfill_plan_refuses_truncated_or_inconsistent_date_evidence(tmp_path):
    path = _report(tmp_path / "coverage.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["sources"]["tqcenter"]["security_coverage"][0]["missing_trade_dates"] = [
        "2026-01-06"
    ]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="exact missing dates"):
        build_daily_bar_backfill_plan(path)


def test_backfill_plan_refuses_out_of_scope_data(tmp_path):
    path = _report(tmp_path / "coverage.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["sources"]["tqcenter"]["out_of_scope_rows"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="out-of-scope"):
        build_daily_bar_backfill_plan(path)


def test_backfill_plan_no_gaps_is_explicit(tmp_path):
    path = _report(tmp_path / "coverage.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    for source in payload["sources"].values():
        source["observed_rows"] = source["expected_rows"]
        source["missing_rows"] = 0
        for item in source["security_coverage"]:
            item["observed_rows"] = item["expected_rows"]
            item["missing_rows"] = 0
            item["missing_trade_dates"] = []
    path.write_text(json.dumps(payload), encoding="utf-8")
    plan = build_daily_bar_backfill_plan(path)
    assert plan["status"] == "no_backfill_required"
    assert plan["tasks"] == []


def test_index_backfill_plan_uses_exact_index_identity_and_calendar_only(tmp_path):
    path = tmp_path / "index.json"
    path.write_text(json.dumps({
        "calendar_baseline_complete": True,
        "sources": {
            "tqcenter": {
                "expected_rows": 2, "observed_rows": 1, "missing_rows": 1,
                "out_of_scope_rows": 0,
                "index_coverage": [{
                    "index_code": "000001.SH", "expected_rows": 2,
                    "observed_rows": 1, "missing_rows": 1, "out_of_scope_rows": 0,
                    "missing_trade_dates": ["2026-01-08"],
                }],
            },
        },
    }), encoding="utf-8")
    plan = build_daily_bar_backfill_plan(path, domain="index")
    assert plan["status"] == "review_required"
    assert plan["suspension_events_complete"] is None
    assert plan["tasks"][0]["index_code"] == "000001.SH"
    assert plan["tasks"][0]["missing_dates"] == ["2026-01-08"]


def test_industry_backfill_plan_preserves_taxonomy_version_identity(tmp_path):
    path = tmp_path / "industry.json"
    path.write_text(json.dumps({
        "calendar_baseline_complete": True,
        "sources": {
            "tqcenter": {
                "expected_rows": 2, "observed_rows": 1, "missing_rows": 1,
                "out_of_scope_rows": 0,
                "industry_coverage": [{
                    "classification_system": "sw",
                    "classification_version": "2026",
                    "industry_code": "I1",
                    "expected_rows": 2, "observed_rows": 1,
                    "missing_rows": 1, "out_of_scope_rows": 0,
                    "missing_trade_dates": ["2026-01-08"],
                }],
            },
        },
    }), encoding="utf-8")
    plan = build_daily_bar_backfill_plan(path, domain="industry")
    task = plan["tasks"][0]
    assert task["classification_system"] == "sw"
    assert task["classification_version"] == "2026"
    assert task["industry_code"] == "I1"
    assert task["missing_dates"] == ["2026-01-08"]


def test_backfill_plan_rejects_unknown_domain(tmp_path):
    path = _report(tmp_path / "coverage.json")
    with pytest.raises(ValueError, match="domain must be"):
        build_daily_bar_backfill_plan(path, domain="fund")
