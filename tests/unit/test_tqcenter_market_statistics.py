from datetime import date

import pytest

from ashare_data.collection.market_statistics import fetch_tqcenter_statistics


def test_stock_series_preserves_values_and_request():
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        return {"600000.SH": {"GP15": [{"Date": "20260105", "Value": ["2", "100.00"]}]}}

    rows = fetch_tqcenter_statistics(fetch, scope="stock", codes=["600000.SH"],
        fields=["GP15"], start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
    assert calls[0]["stock_list"] == ["600000.SH"]
    assert rows == [{"scope": "stock", "code": "600000.SH", "field": "GP15",
                     "date": "2026-01-05", "values": ["2", "100.00"],
                     "source_payload": {"Date": "20260105", "Value": ["2", "100.00"]}}]


def test_market_series_has_no_security_code():
    def fetch(**kwargs):
        assert "stock_list" not in kwargs
        return {"SC3": [{"Date": "20260105", "Value": ["67", "49"]}]}

    rows = fetch_tqcenter_statistics(fetch, scope="market", fields=["SC3"],
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
    assert rows[0]["code"] is None


def test_missing_sector_data_is_reported():
    with pytest.raises(ValueError, match="missing"):
        fetch_tqcenter_statistics(lambda **kw: {"881386.SH": None}, scope="sector",
            codes=["881386.SH"], fields=["BK1"], start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31))


def test_duplicate_dates_are_rejected():
    point = {"Date": "20260105", "Value": ["1"]}
    with pytest.raises(ValueError, match="duplicated"):
        fetch_tqcenter_statistics(lambda **kw: {"SC3": [point, point]}, scope="market",
            fields=["SC3"], start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
