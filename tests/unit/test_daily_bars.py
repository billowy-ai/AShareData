from datetime import date, datetime
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.daily_bars import (
    DailyBarsCollector, _validated_scope, fetch_akshare_daily_bars,
    fetch_baostock_daily_bars, tqcenter_collector,
)
from ashare_data.collection.protocol import CollectionRequest


def request(source="akshare", codes=("600000.SH",), start=date(2026, 12, 10), end=date(2026, 12, 18)):
    return CollectionRequest(source, "stock_daily", f"{source}-daily-test",
        start_date=start, end_date=end, security_codes=codes)


def test_daily_bars_collector_normalizes_one_symbol_and_units():
    calls = []
    def fetch(code, start, end):
        calls.append((code, start, end))
        return [{"d":"2026-12-14","o":"10","h":"11","l":"9","c":"10.5","v":"12","a":"123.45"}]
    collector = DailyBarsCollector("tqcenter", fetch,
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="lot", turnover_unit="10k_CNY")
    rows = collector.collect(request("tqcenter"))
    assert len(calls) == 1 and calls[0][0] == "600000.SH"
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["volume"] == 1200 and rows[0]["turnover"] == 1234500
    assert rows[0]["close"] == 10.5


def test_daily_bars_collector_rejects_multi_symbol_and_overwide_ranges():
    collector = DailyBarsCollector("baostock", lambda *_: [],
        columns={"trade_date":"date"}, volume_unit="share", turnover_unit="CNY")
    with pytest.raises(ValueError, match="exactly one"):
        collector.collect(request("baostock", ("600000.SH", "000001.SZ")))
    with pytest.raises(ValueError, match="10 calendar days"):
        _validated_scope("600000.SH", date(2026, 12, 1), date(2026, 12, 11))
    with pytest.raises(TypeError, match="datetime.date"):
        _validated_scope("600000.SH", datetime(2026, 12, 1), date(2026, 12, 2))


def test_daily_bars_collector_rejects_wrong_dataset_and_out_of_range_rows():
    collector = DailyBarsCollector("baostock", lambda *_: [
        {"date":"2026-12-20","open":10,"high":11,"low":9,"close":10,"volume":1,"amount":1}],
        columns={"trade_date":"date","open":"open","high":"high","low":"low","close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share", turnover_unit="CNY")
    wrong = CollectionRequest("baostock","index_daily","wrong-dataset",
        start_date=date(2026,12,10),end_date=date(2026,12,18),security_codes=("600000.SH",))
    with pytest.raises(ValueError, match="does not match"):
        collector.collect(wrong)
    with pytest.raises(ValueError, match="outside"):
        collector.collect(request("baostock"))


def test_provider_unit_contracts_cannot_be_silently_overridden():
    with pytest.raises(ValueError, match="units must be"):
        DailyBarsCollector("baostock", lambda *_: [], columns={}, volume_unit="lot", turnover_unit="CNY")
    with pytest.raises(ValueError, match="units must be"):
        DailyBarsCollector("akshare", lambda *_: [], columns={}, volume_unit="share", turnover_unit="CNY")


def test_baostock_fetch_uses_single_symbol_daily_unadjusted_and_logs_out(monkeypatch):
    calls = {}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["date","code","open","high","low","close","volume","amount"]
        def __init__(self):
            self.rows = iter([["2026-12-14","sh.600000","10","11","9","10.5","1200","12345"]])
        def next(self):
            try:
                self.current = next(self.rows)
                return True
            except StopIteration:
                return False
        def get_row_data(self):
            return self.current
    fake = SimpleNamespace()
    fake.login = lambda: SimpleNamespace(error_code="0", error_msg="")
    def query(*args, **kwargs):
        calls["args"], calls["kwargs"] = args, kwargs
        return Result()
    fake.query_history_k_data_plus = query
    fake.logout = lambda: calls.update(logout=True)
    monkeypatch.setitem(sys.modules, "baostock", fake)
    rows = fetch_baostock_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["args"][0] == "sh.600000"
    assert calls["kwargs"] == {"start_date":"2026-12-10","end_date":"2026-12-18","frequency":"d","adjustflag":"3"}
    assert rows[0]["code"] == "sh.600000" and calls["logout"] is True


def test_baostock_rejects_wrong_returned_security_and_still_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["date","code","open","high","low","close","volume","amount"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True
            return True
        def get_row_data(self):
            return ["2026-12-14","sz.000001","10","11","9","10.5","1200","12345"]
    fake = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_history_k_data_plus=lambda *a, **k: Result(),
        logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="different security"):
        fetch_baostock_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["logout"] is True


def test_akshare_fetch_passes_exact_bounded_unadjusted_arguments(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        index = [0]
        def to_dict(self, orient):
            calls["orient"] = orient
            return [{"日期":"2026-12-14","开盘":10,"最高":11,"最低":9,"收盘":10.5,"成交量":12,"成交额":12345}]
    def hist(**kwargs):
        calls["kwargs"] = kwargs
        return Frame()
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist_em=hist))
    rows = fetch_akshare_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["kwargs"] == {"symbol":"600000","period":"daily","start_date":"20261210","end_date":"20261218","adjust":""}
    assert calls["orient"] == "records" and rows[0]["成交量"] == 12


def test_akshare_rejects_more_than_ten_rows(monkeypatch):
    frame = SimpleNamespace(empty=False,index=list(range(11)),to_dict=lambda **_: [])
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist_em=lambda **_: frame))
    with pytest.raises(ValueError, match="more than 10"):
        fetch_akshare_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))


def test_tqcenter_adapter_is_injected_without_desktop_client():
    calls = []
    def injected(code, start, end):
        calls.append((code,start,end))
        return [{"dt":"2026-12-14","o":10,"h":11,"l":9,"c":10.5,"v":100,"a":1000}]
    collector = tqcenter_collector(injected,
        columns={"trade_date":"dt","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="share",turnover_unit="CNY")
    rows = collector.collect(request("tqcenter"))
    assert rows[0]["source"] == "tqcenter"
    assert len(calls) == 1 and calls[0][0] == "600000.SH"
