from datetime import date

from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources


def _row(source):
    return {
        "security_code": "600000.SH", "trade_date": date(2026, 12, 14),
        "open": 10, "high": 11, "low": 9, "close": 10.5,
        "volume": 1200, "turnover": 12345, "source": source,
    }


def test_reconciliation_flags_missing_provider_observation_as_coverage_gap():
    report = reconcile_stock_daily_sources({
        "baostock": [_row("baostock")],
        "akshare": [],
        "tqcenter": [],
    })

    assert report[0]["comparison_status"] == "coverage_gap"
    assert report[0]["source_ids"] == ["baostock"]
    assert report[0]["missing_source_ids"] == ["akshare", "tqcenter"]


def test_reconciliation_keeps_single_source_mode_distinct_from_missing_provider():
    report = reconcile_stock_daily_sources({"baostock": [_row("baostock")]})

    assert report[0]["comparison_status"] == "single_source"
    assert "missing_source_ids" not in report[0]


def test_reconciliation_reports_value_conflict_and_missing_provider_together():
    akshare = _row("akshare")
    akshare["close"] = 10.6
    report = reconcile_stock_daily_sources({
        "baostock": [_row("baostock")],
        "akshare": [akshare],
        "tqcenter": [],
    })

    assert report[0]["comparison_status"] == "mismatch"
    assert report[0]["missing_source_ids"] == ["tqcenter"]
    assert report[0]["field_differences"][0]["field"] == "close"



def test_daily_bar_coverage_uses_security_validity_intervals_and_calendar():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    ranges = {
        "600000.SH": (date(2026, 1, 2), None),
        "000001.SZ": (date(2026, 1, 5), date(2026, 1, 6)),
    }
    rows = [
        {"security_code": "600000.SH", "trade_date": days[0]},
        {"security_code": "600000.SH", "trade_date": days[1]},
        {"security_code": "600000.SH", "trade_date": days[2]},
        {"security_code": "000001.SZ", "trade_date": days[1]},
    ]
    report = audit_stock_daily_coverage(
        {"baostock": rows}, expected_trade_dates=days,
        security_ranges=ranges, calendar_baseline_complete=True,
    )
    source = report["sources"]["baostock"]
    assert report["expected_security_date_pairs"] == 4
    assert source["observed_rows"] == 4
    assert source["missing_rows"] == 0
    assert source["coverage_ratio"] == 1.0
    assert report["absence_means_suspended"] is False


def test_daily_bar_coverage_reports_missing_rows_and_out_of_scope_rows():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"akshare": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 2)},
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 3)},
        ]},
        expected_trade_dates=[date(2026, 1, 2), date(2026, 1, 5)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True,
    )
    source = report["sources"]["akshare"]
    assert report["status"] == "coverage_gap"
    assert source["missing_rows"] == 1
    assert source["out_of_scope_rows"] == 1


def test_daily_bar_coverage_does_not_claim_complete_with_unverified_calendar():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"tqcenter": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 2)},
        ]},
        expected_trade_dates=[date(2026, 1, 2)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=False,
    )
    assert report["status"] == "calendar_baseline_unverified"


def test_daily_bar_coverage_rejects_invalid_security_ranges():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    with pytest.raises(ValueError, match="later than"):
        audit_stock_daily_coverage(
            {"baostock": []}, expected_trade_dates=[date(2026, 1, 2)],
            security_ranges={"600000.SH": (date(2026, 1, 2), date(2026, 1, 2))},
            calendar_baseline_complete=True,
        )
