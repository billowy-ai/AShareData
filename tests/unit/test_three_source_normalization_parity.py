from datetime import date

import pytest

from ashare_data.collection.daily_bars import DailyBarsCollector
from ashare_data.collection.index_daily import IndexDailyCollector
from ashare_data.collection.protocol import CollectionRequest


START = END = date(2026, 12, 14)

PROVIDER_CASES = [
    (
        "baostock",
        {"date": "2026-12-14", "open": 10, "high": 11, "low": 9,
         "close": 10.5, "volume": 1200, "amount": 1234500},
        {"trade_date": "date", "open": "open", "high": "high", "low": "low",
         "close": "close", "volume": "volume", "turnover": "amount"},
        "share", "CNY",
    ),
    (
        "akshare",
        {"日期": "2026-12-14", "开盘": 10, "最高": 11, "最低": 9,
         "收盘": 10.5, "成交量": 12, "成交额": 1234500},
        {"trade_date": "日期", "open": "开盘", "high": "最高", "low": "最低",
         "close": "收盘", "volume": "成交量", "turnover": "成交额"},
        "lot", "CNY",
    ),
    (
        "tqcenter",
        {"trade_date": "2026-12-14", "open": 10, "high": 11, "low": 9,
         "close": 10.5, "volume": 1200, "turnover": 123.45},
        {"trade_date": "trade_date", "open": "open", "high": "high", "low": "low",
         "close": "close", "volume": "volume", "turnover": "turnover"},
        "share", "10k_CNY",
    ),
]


@pytest.mark.parametrize("source,record,columns,volume_unit,turnover_unit", PROVIDER_CASES)
def test_three_sources_normalize_stock_daily_to_same_units(
    source, record, columns, volume_unit, turnover_unit,
):
    request = CollectionRequest(
        source, "stock_daily", f"parity-{source}", START, END,
        security_codes=("600000.SH",),
    )
    collector = DailyBarsCollector(
        source, lambda *_: [record], columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
    )
    row = collector.collect(request)[0]
    assert row["security_code"] == "600000.SH"
    assert row["trade_date"] == date(2026, 12, 14)
    assert row["volume"] == 1200
    assert row["turnover"] == 1234500
    assert row["open"] == 10
    assert row["close"] == 10.5


@pytest.mark.parametrize("source,record,columns,volume_unit,turnover_unit", PROVIDER_CASES)
def test_three_sources_normalize_index_daily_to_same_units(
    source, record, columns, volume_unit, turnover_unit,
):
    request = CollectionRequest(
        source, "index_daily", f"index-parity-{source}", START, END,
        security_codes=("000001.SH",),
    )
    collector = IndexDailyCollector(
        source, lambda *_: [record], columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
    )
    row = collector.collect(request)[0]
    assert row["index_code"] == "000001.SH"
    assert row["trade_date"] == date(2026, 12, 14)
    assert row["volume"] == 1200
    assert row["turnover"] == 1234500
    assert row["open"] == 10
    assert row["close"] == 10.5
