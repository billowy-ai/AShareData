import json
from pathlib import Path

import pytest

from scripts.audit_market_daily_coverage import build_market_daily_acceptance


def _report(path: Path, *, status="complete", mismatch=0, conflict=0, domain="stock"):
    payload = {
        "row_count": 10,
        "counts": {"mismatch": mismatch, "coverage_gap": 0},
        "rows": [
            {"comparison_status": "mismatch" if i < mismatch else "matched"}
            for i in range(10)
        ],
        "preferred_conflict_rows": conflict,
        "coverage_audit": {
            "status": status,
            "calendar_baseline_complete": status != "calendar_baseline_unverified",
            "suspension_events_complete": status != "suspension_baseline_unverified",
            "sources": {
                "tqcenter": {
                    "expected_rows": 10, "observed_rows": 10,
                    "missing_rows": 0, "out_of_scope_rows": 0,
                },
            },
        },
    }
    if domain == "industry":
        payload = {
            "status": status, "preferred_conflict_rows": conflict,
            "row_count": 10, "counts": {"mismatch": mismatch, "coverage_gap": 0},
            "calendar_baseline_complete": status != "calendar_baseline_unverified",
            "sources": {
                "preferred": {
                    "expected_rows": 10, "observed_rows": 10,
                    "missing_rows": 0, "out_of_scope_rows": 0,
                },
            },
        }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_market_daily_acceptance_combines_all_three_domains(tmp_path):
    reports = {
        "stock": _report(tmp_path / "stock.json"),
        "index": _report(tmp_path / "index.json"),
        "industry": _report(tmp_path / "industry.json", domain="industry"),
    }
    result = build_market_daily_acceptance(reports)
    assert result["status"] == "complete"
    assert result["included_domains"] == ["index", "industry", "stock"]
    assert all(len(item["report_sha256"]) == 64 for item in result["domains"].values())


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (("calendar_baseline_unverified", "coverage_gap"), "coverage_gap"),
        (("calendar_baseline_unverified", "complete"), "calendar_baseline_unverified"),
        (("suspension_baseline_unverified", "complete"), "suspension_baseline_unverified"),
    ],
)
def test_market_daily_acceptance_status_precedence(tmp_path, statuses, expected):
    result = build_market_daily_acceptance({
        "stock": _report(tmp_path / "stock.json", status=statuses[0]),
        "index": _report(tmp_path / "index.json", status=statuses[1]),
    })
    assert result["status"] == expected


def test_market_daily_acceptance_fails_on_cross_source_or_preferred_conflict(tmp_path):
    mismatch = build_market_daily_acceptance({
        "stock": _report(tmp_path / "stock.json", mismatch=1),
    })
    preferred = build_market_daily_acceptance({
        "stock": _report(tmp_path / "preferred.json", conflict=2),
    })
    assert mismatch["status"] == "source_conflict"
    assert preferred["status"] == "source_conflict"


def test_market_daily_acceptance_rejects_missing_or_invalid_reports(tmp_path):
    with pytest.raises(FileNotFoundError):
        build_market_daily_acceptance({"stock": tmp_path / "missing.json"})
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"coverage_audit":{"status":"unknown"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported coverage status"):
        build_market_daily_acceptance({"stock": invalid})
    with pytest.raises(ValueError, match="at least one"):
        build_market_daily_acceptance({})


def test_market_daily_acceptance_counts_missing_provider_as_coverage_gap(tmp_path):
    path = tmp_path / "stock-gap.json"
    payload = {
        "row_count": 5, "counts": {"mismatch": 0, "coverage_gap": 2},
        "rows": [
            {"comparison_status": "coverage_gap"},
            {"comparison_status": "coverage_gap"},
            {"comparison_status": "matched"},
            {"comparison_status": "matched"},
            {"comparison_status": "matched"},
        ],
        "preferred_conflict_rows": 0,
        "coverage_audit": {
            "status": "complete", "calendar_baseline_complete": True,
            "suspension_events_complete": True,
            "sources": {
                "tqcenter": {
                    "expected_rows": 5, "observed_rows": 5,
                    "missing_rows": 0, "out_of_scope_rows": 0,
                },
            },
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert build_market_daily_acceptance({"stock": path})["status"] == "coverage_gap"



def test_market_daily_acceptance_detects_source_gap_even_if_summary_says_complete(tmp_path):
    path = tmp_path / "inconsistent-stock.json"
    payload = {
        "row_count": 5, "counts": {"mismatch": 0, "coverage_gap": 0},
        "rows": [{"comparison_status": "matched"} for _ in range(5)],
        "preferred_conflict_rows": 0,
        "coverage_audit": {
            "status": "complete", "calendar_baseline_complete": True,
            "suspension_events_complete": True,
            "sources": {
                "tqcenter": {
                    "expected_rows": 5, "observed_rows": 4,
                    "missing_rows": 1, "out_of_scope_rows": 0,
                },
            },
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = build_market_daily_acceptance({"stock": path})
    assert result["status"] == "coverage_gap"
    assert result["domains"]["stock"]["reported_status"] == "complete"
    assert result["domains"]["stock"]["source_missing_rows"] == 1


def test_market_daily_acceptance_does_not_trust_complete_when_calendar_is_unverified(tmp_path):
    path = _report(tmp_path / "calendar-unverified.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["coverage_audit"]["calendar_baseline_complete"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert build_market_daily_acceptance({"stock": path})["status"] == "calendar_baseline_unverified"


def test_market_daily_acceptance_requires_stock_suspension_baseline_flag(tmp_path):
    path = _report(tmp_path / "suspension-unverified.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["coverage_audit"]["suspension_events_complete"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert build_market_daily_acceptance({"stock": path})["status"] == "suspension_baseline_unverified"


def test_market_daily_acceptance_rejects_inconsistent_source_counts(tmp_path):
    path = _report(tmp_path / "bad-counts.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["coverage_audit"]["sources"]["tqcenter"]["observed_rows"] = 9
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="observed_rows"):
        build_market_daily_acceptance({"stock": path})



def test_market_daily_acceptance_rejects_suppressed_row_level_mismatch(tmp_path):
    path = _report(tmp_path / "suppressed-mismatch.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["rows"][0]["comparison_status"] = "mismatch"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch count"):
        build_market_daily_acceptance({"stock": path})


def test_market_daily_acceptance_rejects_row_count_mismatch(tmp_path):
    path = _report(tmp_path / "row-count-mismatch.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["row_count"] = 9
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="row_count"):
        build_market_daily_acceptance({"stock": path})
