from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.industry import (
    IndustryDailyCollector,
    IndustryMasterCollector,
    akshare_industry_master_collector,
    normalize_industry_daily,
    normalize_industry_master,
    tqcenter_industry_daily_collector,
    tqcenter_industry_master_collector,
)

START = date(2026, 12, 1)
END = date(2026, 12, 10)
STAMP = datetime(2026, 12, 11, tzinfo=timezone.utc)


def master_rows():
    return [{"code": "BK0475", "name": "银行", "parent": "BK0001", "level": "1"}]


def test_industry_master_keeps_taxonomy_and_version_explicit():
    rows = normalize_industry_master(
        master_rows(), classification_system="eastmoney_industry",
        classification_version="provider_current", source="akshare",
        columns={"industry_code": "code", "industry_name": "name",
                 "parent_code": "parent", "level": "level"},
        collected_at=STAMP,
    )
    assert rows == [{
        "classification_system": "eastmoney_industry",
        "classification_version": "provider_current",
        "industry_code": "BK0475", "industry_name": "银行",
        "parent_code": "BK0001", "level": "1",
        "source": "akshare", "collected_at": STAMP,
    }]


def test_industry_master_rejects_duplicate_empty_and_bad_codes():
    kwargs = dict(classification_system="sw", classification_version="2026",
                  source="fixture", columns={"industry_code": "code", "industry_name": "name"})
    with pytest.raises(ValueError, match="duplicate"):
        normalize_industry_master([{"code": "I1", "name": "A"}, {"code": "I1", "name": "A"}], **kwargs)
    with pytest.raises(ValueError, match="empty"):
        normalize_industry_master([], **kwargs)
    with pytest.raises(ValueError, match="invalid industry_code"):
        normalize_industry_master([{"code": "../x", "name": "A"}], **kwargs)


def test_industry_daily_converts_lots_and_turnover_units():
    rows = normalize_industry_daily(
        [{"d": "2026-12-02", "o": "10", "h": "11", "l": "9", "c": "10.5",
          "v": "12", "a": "345"}],
        classification_system="eastmoney_industry", classification_version="provider_current",
        industry_code="BK0475", source="akshare", start_date=START, end_date=END,
        collected_at=STAMP,
        columns={"trade_date": "d", "open": "o", "high": "h", "low": "l",
                 "close": "c", "volume": "v", "turnover": "a"},
        volume_unit="lot", turnover_unit="10k_CNY",
    )
    assert rows[0]["volume"] == Decimal("1200")
    assert rows[0]["turnover"] == Decimal("3450000")
    assert rows[0]["trade_date"] == date(2026, 12, 2)
    assert rows[0]["classification_system"] == "eastmoney_industry"


def test_industry_daily_rejects_duplicate_out_of_range_and_bad_ohlc():
    common = dict(classification_system="sw", classification_version="v1",
                  industry_code="I1", source="fixture", start_date=START, end_date=END,
                  volume_unit="share")
    row = {"trade_date": "2026-12-02", "open": 10, "high": 11, "low": 9,
           "close": 10, "volume": 1, "turnover": 100}
    with pytest.raises(ValueError, match="duplicate"):
        normalize_industry_daily([row, row], **common)
    with pytest.raises(ValueError, match="outside"):
        normalize_industry_daily([{**row, "trade_date": "2026-11-30"}], **common)
    with pytest.raises(ValueError, match="OHLC"):
        normalize_industry_daily([{**row, "high": 8}], **common)


def test_industry_daily_rejects_naive_timestamp_and_bad_units():
    row = {"trade_date": "2026-12-02", "open": 10, "high": 11, "low": 9,
           "close": 10, "volume": 1, "turnover": 100}
    common = dict(classification_system="sw", classification_version="v1",
                  industry_code="I1", source="fixture", start_date=START, end_date=END,
                  volume_unit="share")
    with pytest.raises(ValueError, match="timezone-aware"):
        normalize_industry_daily([row], collected_at=datetime(2026, 12, 11), **common)
    with pytest.raises(ValueError, match="unsupported"):
        normalize_industry_daily([row], volume_unit="unknown", **{k:v for k,v in common.items() if k!="volume_unit"})


def test_industry_daily_collector_enforces_provider_unit_contract():
    with pytest.raises(ValueError, match="AKShare"):
        IndustryDailyCollector("akshare", lambda *_: [], classification_system="em",
            classification_version="current", columns={}, volume_unit="share")


def test_tqcenter_collectors_use_injected_callables_without_native_client():
    master = tqcenter_industry_master_collector(
        lambda: master_rows(), classification_system="tqcenter_sw",
        classification_version="injected-v1",
        columns={"industry_code": "code", "industry_name": "name"},
    )
    daily = tqcenter_industry_daily_collector(
        lambda *_: [{"d": "2026-12-02", "o": 10, "h": 11, "l": 9, "c": 10,
                     "v": 100, "a": 1000}],
        classification_system="tqcenter_sw", classification_version="injected-v1",
        columns={"trade_date": "d", "open": "o", "high": "h", "low": "l",
                 "close": "c", "volume": "v", "turnover": "a"},
        volume_unit="share", turnover_unit="CNY",
    )
    assert master.fetch_all()[0]["code"] == "BK0475"
    result = daily.fetch_one("BK0475", START, END)
    assert result[0]["v"] == 100


def test_akshare_industry_master_uses_current_board_api(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        def to_dict(self, orient):
            calls["orient"] = orient
            return [{"板块代码": "BK0475", "板块名称": "银行"}]
    def fetch():
        calls["called"] = True
        return Frame()
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_board_industry_name_em=fetch))
    rows = akshare_industry_master_collector().fetch_all()
    assert calls["called"] and rows[0]["板块代码"] == "BK0475"

def test_akshare_industry_daily_uses_bounded_unadjusted_request(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        def to_dict(self, orient):
            calls["orient"] = orient
            return [{"日期": "2026-12-02", "开盘": 10, "最高": 11, "最低": 9,
                     "收盘": 10, "成交量": 12, "成交额": 345}]
    def fetch(**kwargs):
        calls["kwargs"] = kwargs
        return Frame()
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_board_industry_hist_em=fetch))
    from ashare_data.collection.industry import fetch_akshare_industry_daily
    rows = fetch_akshare_industry_daily("银行", START, END)
    assert calls["kwargs"] == {
        "symbol": "银行", "period": "daily", "start_date": "20261201",
        "end_date": "20261210", "adjust": "",
    }
    assert calls["orient"] == "records" and rows[0]["收盘"] == 10


def test_industry_collectors_enforce_request_contract():
    from ashare_data.collection.protocol import CollectionRequest
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_daily", run_id="industry-test",
        start_date=START, end_date=END, parameters={"industry_codes": ["BK0475"]},
    )
    collector = tqcenter_industry_daily_collector(
        lambda *_: [{"d": "2026-12-02", "o": 10, "h": 11, "l": 9,
                     "c": 10, "v": 100, "a": 1000}],
        classification_system="tqcenter_industry", classification_version="v1",
        columns={"trade_date": "d", "open": "o", "high": "h", "low": "l",
                 "close": "c", "volume": "v", "turnover": "a"},
        volume_unit="share", turnover_unit="CNY",
    )
    result = collector.collect(request)
    assert result[0]["industry_code"] == "BK0475"
    assert result[0]["trade_date"] == "2026-12-02"

def test_industry_master_collector_returns_provider_native_raw_rows():
    from ashare_data.collection.protocol import CollectionRequest
    collector = IndustryMasterCollector(
        "tqcenter", lambda: master_rows(), classification_system="tqcenter_sw",
        classification_version="v1",
        columns={"industry_code": "code", "industry_name": "name"},
    )
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_master", run_id="industry-master-raw",
        parameters={"max_rows": 10},
    )
    rows = list(collector.collect(request))
    assert rows == master_rows()

def test_industry_daily_collector_rejects_duplicate_codes_and_datetime_bounds():
    from ashare_data.collection.protocol import CollectionRequest
    collector = tqcenter_industry_daily_collector(
        lambda *_: [{"d": "2026-12-02", "o": 10, "h": 11, "l": 9,
                     "c": 10, "v": 100, "a": 1000}],
        classification_system="tqcenter_industry", classification_version="v1",
        columns={"trade_date": "d", "open": "o", "high": "h", "low": "l",
                 "close": "c", "volume": "v", "turnover": "a"},
        volume_unit="share", turnover_unit="CNY",
    )
    duplicate = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_daily", run_id="industry-duplicate",
        start_date=START, end_date=END,
        parameters={"industry_codes": ["BK0475", "BK0475"]},
    )
    with pytest.raises(ValueError, match="unique"):
        list(collector.collect(duplicate))
    invalid_date = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_daily", run_id="industry-datetime",
        start_date=datetime(2026, 12, 1), end_date=END,
        parameters={"industry_codes": ["BK0475"]},
    )
    with pytest.raises(TypeError, match="pure date"):
        list(collector.collect(invalid_date))
