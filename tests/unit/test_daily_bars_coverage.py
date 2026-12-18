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
