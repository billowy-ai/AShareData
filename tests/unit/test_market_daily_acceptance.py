import json
from pathlib import Path

import pytest

from scripts.audit_market_daily_coverage import build_market_daily_acceptance


def _report(path: Path, *, status="complete", mismatch=0, conflict=0, domain="stock"):
    payload = {
        "row_count": 10,
        "counts": {"mismatch": mismatch, "coverage_gap": 0},
        "preferred_conflict_rows": conflict,
        "coverage_audit": {"status": status, "calendar_baseline_complete": status != "calendar_baseline_unverified"},
    }
    if domain == "industry":
        payload = {
            "status": status, "preferred_conflict_rows": conflict,
            "row_count": 10, "counts": {"mismatch": mismatch, "coverage_gap": 0},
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
        "preferred_conflict_rows": 0,
        "coverage_audit": {"status": "complete"},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert build_market_daily_acceptance({"stock": path})["status"] == "coverage_gap"
