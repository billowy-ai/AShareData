from datetime import date, datetime, timezone
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.index_daily import (
    IndexDailyCollector, akshare_index_collector, fetch_akshare_index_daily_bars,
    fetch_baostock_index_daily_bars, fetch_tqcenter_index_daily_bars, normalize_index_daily, tqcenter_index_collector,
)
from ashare_data.collection.protocol import CollectionRequest


def request(source="tqcenter", codes=("000001.SH",)):
    return CollectionRequest(source, "index_daily", f"{source}-index-test",
        start_date=date(2026, 12, 10), end_date=date(2026, 12, 18), security_codes=codes)


def test_index_daily_normalizes_index_points_and_source_units():
    rows = normalize_index_daily(
        [{"d":"2026-12-14","o":"3900","h":"3920","l":"3890","c":"3910","v":"12","a":"123.45"}],
        index_code="000001.SH", source="tqcenter", collected_at=datetime(2026,12,18,tzinfo=timezone.utc),
        start_date=date(2026,12,10), end_date=date(2026,12,18),
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="lot", turnover_unit="10k_CNY")
    assert rows[0]["index_code"] == "000001.SH"
    assert rows[0]["close"] == 3910
    assert rows[0]["volume"] == 1200
    assert rows[0]["turnover"] == 1234500
    assert "source_record_id" not in rows[0]


def test_index_daily_collector_supports_multiple_codes_and_injected_tqcenter():
    calls=[]
    def fetch(code, *_):
        calls.append(code)
        return [{"d":"2026-12-14","o":3900,"h":3920,"l":3890,"c":3910,"v":100,"a":1000}]
    collector=tqcenter_index_collector(fetch,columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},volume_unit="share",turnover_unit="CNY")
    rows=collector.collect(request("tqcenter",("000001.SH","399001.SZ")))
    assert calls == ["000001.SH","399001.SZ"]
    assert [r["index_code"] for r in rows] == ["000001.SH","399001.SZ"]


def test_index_daily_collector_rejects_wrong_request_and_empty_response():
    collector=IndexDailyCollector("tqcenter",lambda *_:[],columns={},volume_unit="share",turnover_unit="CNY")
    with pytest.raises(ValueError,match="does not match"):
        collector.collect(request("akshare"))
    with pytest.raises(ValueError,match="no index bars"):
        collector.collect(request())


def test_baostock_index_fetch_uses_unadjusted_daily_and_checks_identity(monkeypatch):
    calls={}
    class Result:
        error_code="0"; error_msg=""
        fields=["date","code","open","high","low","close","volume","amount"]
        def __init__(self): self.rows=iter([["2026-12-14","sh.000001","3900","3920","3890","3910","1200","12345"]])
        def next(self):
            try: self.current=next(self.rows); return True
            except StopIteration: return False
        def get_row_data(self): return self.current
    fake=SimpleNamespace(login=lambda:SimpleNamespace(error_code="0",error_msg=""),
        query_history_k_data_plus=lambda *a,**k:(calls.update(args=a,kwargs=k) or Result()),
        logout=lambda:calls.update(logout=True))
    monkeypatch.setitem(sys.modules,"baostock",fake)
    rows=fetch_baostock_index_daily_bars("000001.SH",date(2026,12,10),date(2026,12,18))
    assert calls["args"][0] == "sh.000001"
    assert calls["kwargs"]["adjustflag"] == "3"
    assert rows[0]["code"] == "sh.000001" and calls["logout"] is True


def test_akshare_index_fetch_uses_bounded_unadjusted_hist_interface(monkeypatch):
    calls={}
    class Frame:
        empty=False
        def to_dict(self,orient):
            calls["orient"]=orient
            return [{"日期":"2026-12-14","开盘":3900,"最高":3920,"最低":3890,"收盘":3910,"成交量":12,"成交额":12345}]
    def hist(**kwargs): calls["kwargs"]=kwargs; return Frame()
    monkeypatch.setitem(sys.modules,"akshare",SimpleNamespace(index_zh_hist_em=hist))
    rows=fetch_akshare_index_daily_bars("000001.SH",date(2026,12,10),date(2026,12,18))
    assert calls["kwargs"] == {"symbol":"000001","period":"daily","start_date":"20261210","end_date":"20261218"}
    assert calls["orient"] == "records" and rows[0]["收盘"] == 3910


def test_akshare_index_fetch_supports_pre_rename_api(monkeypatch):
    calls={}
    class Frame:
        empty=False
        def to_dict(self,orient):
            return [{"日期":"2026-12-14","开盘":3900,"最高":3920,"最低":3890,"收盘":3910,"成交量":12,"成交额":12345}]
    def old_hist(**kwargs): calls["kwargs"]=kwargs; return Frame()
    monkeypatch.setitem(sys.modules,"akshare",SimpleNamespace(index_zh_a_hist=old_hist))
    rows=fetch_akshare_index_daily_bars("000001.SH",date(2026,12,10),date(2026,12,18))
    assert calls["kwargs"] == {"symbol":"000001","period":"daily","start_date":"20261210","end_date":"20261218"}
    assert rows[0]["收盘"] == 3910


def test_index_daily_provider_unit_contracts_are_explicit():
    with pytest.raises(ValueError,match="units must be"):
        IndexDailyCollector("akshare",lambda *_:[],columns={},volume_unit="share",turnover_unit="CNY")


def test_index_daily_schema_requires_all_market_values_non_null():
    from pathlib import Path
    from ashare_data.dataset_pipeline import build_dataset_table
    from ashare_data.quality.validator import QualityValidator

    root = Path(__file__).resolve().parents[2]
    rows = normalize_index_daily(
        [{"d":"2026-12-14","o":3900,"h":3920,"l":3890,"c":3910,"v":100,"a":12345}],
        index_code="000001.SH", source="tqcenter",
        collected_at=datetime(2026,12,18,tzinfo=timezone.utc),
        start_date=date(2026,12,10), end_date=date(2026,12,18),
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="share", turnover_unit="CNY",
    )
    rows[0]["volume"] = None
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml", root / "configs/quality/rules.yaml"
    )
    _, report = build_dataset_table(
        rows, dataset_name="index_daily",
        registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id="index-null-volume",
    )
    assert report.passed is False
    assert any(check.check_id == "schema_contract" and not check.passed for check in report.checks)
