from datetime import date

import pytest

from ashare_data.collection.market_statistics import fetch_tqcenter_statistics


def test_stock_series_preserves_values_and_request():
    calls = []

    def fetch(*args):
        calls.append(args)
        return {"600000.SH": {"GP15": [{"Date": "20260105", "Value": ["2", "100.00"]}]}}

    rows = fetch_tqcenter_statistics(fetch, scope="stock", codes=["600000.SH"],
        fields=["GP15"], start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
    assert calls[0] == (["600000.SH"], ["GP15"], "20260101", "20260131")
    assert rows == [{"scope": "stock", "code": "600000.SH", "field": "GP15",
                     "date": "2026-01-05", "values": ["2", "100.00"],
                     "source_payload": {"Date": "20260105", "Value": ["2", "100.00"]}}]


def test_market_series_has_no_security_code():
    def fetch(*args):
        assert args == (["SC3"], "20260101", "20260131")
        return {"SC3": [{"Date": "20260105", "Value": ["67", "49"]}]}

    rows = fetch_tqcenter_statistics(fetch, scope="market", fields=["SC3"],
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
    assert rows[0]["code"] is None


def test_missing_sector_data_is_reported():
    with pytest.raises(ValueError, match="missing"):
        fetch_tqcenter_statistics(lambda *_: {"881386.SH": None}, scope="sector",
            codes=["881386.SH"], fields=["BK1"], start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31))


def test_duplicate_dates_are_rejected():
    point = {"Date": "20260105", "Value": ["1"]}
    with pytest.raises(ValueError, match="duplicated"):
        fetch_tqcenter_statistics(lambda *_: {"SC3": [point, point]}, scope="market",
            fields=["SC3"], start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))



def test_missing_requested_field_is_not_silently_accepted():
    with pytest.raises(ValueError, match="field mismatch"):
        fetch_tqcenter_statistics(
            lambda *_: {"SC3": [{"Date": "20260105", "Value": ["1"]}]},
            scope="market", fields=["SC3", "SC4"],
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
        )


def test_empty_requested_series_is_preserved_as_zero_observations():
    rows = fetch_tqcenter_statistics(
        lambda *_: {"SC3": []},
        scope="market", fields=["SC3"],
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
    )
    assert rows == []


def test_statistics_max_rows_is_enforced():
    points = [
        {"Date": "20260105", "Value": ["1"]},
        {"Date": "20260106", "Value": ["2"]},
    ]
    with pytest.raises(ValueError, match="more than 1 rows"):
        fetch_tqcenter_statistics(
            lambda *_: {"SC3": points},
            scope="market", fields=["SC3"],
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
            max_rows=1,
        )


def test_statistics_rejects_string_field_sequence():
    with pytest.raises(TypeError, match="sequence"):
        fetch_tqcenter_statistics(
            lambda *_: {}, scope="market", fields="SC3",
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
        )
