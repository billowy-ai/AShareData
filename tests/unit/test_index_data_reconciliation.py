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
