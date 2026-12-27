from datetime import date

import pytest

from ashare_data.index_data_reconciliation import reconcile_index_daily_sources


def row(source, close=3910, day=date(2026,12,14), code="000001.SH"):
    return {
        "index_code":code, "trade_date":day, "open":3900, "high":3920,
        "low":3890, "close":close, "volume":1000, "turnover":123456,
        "source":source,
    }


def test_index_daily_reconciliation_matches_normalized_sources():
    result = reconcile_index_daily_sources({
        "baostock":[row("baostock")], "tqcenter":[row("tqcenter")],
    })
    assert result[0]["comparison_status"] == "matched"


def test_index_daily_reconciliation_reports_coverage_gap():
    result = reconcile_index_daily_sources({
        "baostock":[row("baostock")], "akshare":[],
    })
    assert result[0]["comparison_status"] == "coverage_gap"
    assert result[0]["missing_source_ids"] == ["akshare"]


def test_index_daily_reconciliation_reports_mismatch_and_missing_source():
    result = reconcile_index_daily_sources({
        "baostock":[row("baostock", close=3910)],
        "akshare":[row("akshare", close=3911)],
        "tqcenter":[],
    })
    assert result[0]["comparison_status"] == "mismatch"
    assert result[0]["missing_source_ids"] == ["tqcenter"]
    assert result[0]["field_differences"][0]["field"] == "close"


def test_index_daily_reconciliation_rejects_duplicates_and_noncanonical_dates():
    with pytest.raises(ValueError, match="duplicate"):
        reconcile_index_daily_sources({"baostock":[row("baostock"), row("baostock")]})
    with pytest.raises(ValueError, match="canonical index_code"):
        reconcile_index_daily_sources({"baostock":[{**row("baostock"),"index_code":"000001"}]})


def test_index_daily_reconciliation_single_source_is_explicit():
    result = reconcile_index_daily_sources({"baostock":[row("baostock")]})
    assert result[0]["comparison_status"] == "single_source"


def test_index_daily_reconciliation_rejects_all_empty_sources():
    with pytest.raises(ValueError, match="no normalized index-daily observations"):
        reconcile_index_daily_sources({"baostock":[], "akshare":[]})



def test_index_coverage_reports_observed_gap_before_calendar_warning():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    report = audit_index_daily_coverage(
        {"tqcenter": []},
        expected_trade_dates=[date(2026, 12, 14)],
        index_ranges={"000001.SH": (date(2020, 1, 1), None)},
        calendar_baseline_complete=False,
    )
    assert report["status"] == "coverage_gap"
    assert report["sources"]["tqcenter"]["missing_rows"] == 1


def test_index_coverage_rejects_duplicate_calendar_dates():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    with pytest.raises(ValueError, match="contains duplicates"):
        audit_index_daily_coverage(
            {"tqcenter": [{"index_code": "000001.SH", "trade_date": date(2026, 12, 14)}]},
            expected_trade_dates=[date(2026, 12, 14), date(2026, 12, 14)],
            index_ranges={"000001.SH": (date(2020, 1, 1), None)},
            calendar_baseline_complete=True,
        )


def test_index_coverage_rejects_unsupported_source():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    with pytest.raises(ValueError, match="unsupported"):
        audit_index_daily_coverage(
            {"unknown": []}, expected_trade_dates=[date(2026, 12, 14)],
            index_ranges={"000001.SH": (date(2020, 1, 1), None)},
            calendar_baseline_complete=True,
        )



def test_index_coverage_reports_missing_distribution_by_index():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    day = date(2026, 12, 14)
    report = audit_index_daily_coverage(
        {"tqcenter": [{"index_code": "000001.SH", "trade_date": day}]},
        expected_trade_dates=[day],
        index_ranges={
            "000001.SH": (date(2020, 1, 1), None),
            "399001.SZ": (date(2020, 1, 1), None),
        },
        calendar_baseline_complete=True,
    )
    source = report["sources"]["tqcenter"]
    assert source["missing_index_count"] == 1
    assert source["fully_missing_index_count"] == 1
    by_code = {item["index_code"]: item for item in source["index_coverage"]}
    assert by_code["000001.SH"]["coverage_ratio"] == 1.0
    assert by_code["399001.SZ"]["coverage_ratio"] == 0.0


def test_index_coverage_can_emit_exact_missing_trade_dates():
    from datetime import date
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 8)]
    report = audit_index_daily_coverage(
        {"tqcenter": [{"index_code": "000001.SH", "trade_date": days[0]}]},
        expected_trade_dates=days,
        index_ranges={"000001.SH": (date(1991, 1, 1), None)},
        calendar_baseline_complete=True,
        include_missing_dates=True,
    )
    item = report["sources"]["tqcenter"]["index_coverage"][0]
    assert item["missing_rows"] == 2
    assert item["missing_trade_dates"] == ["2026-01-06", "2026-01-08"]
