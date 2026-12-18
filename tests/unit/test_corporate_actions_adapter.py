from datetime import date
from types import SimpleNamespace
import sys
import pytest
from ashare_data.collection.corporate_actions import (
    AKShareDividendDetailCollector, fetch_akshare_dividend_detail,
    fetch_baostock_dividend_year, fetch_tqcenter_dividend_factors,
    TQCenterDividendCollector,
)
from ashare_data.collection.protocol import CollectionRequest
START, END = date(2026, 12, 14), date(2026, 12, 18)


def test_baostock_year_query_is_single_security_and_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code, error_msg = "0", ""
        fields = ["dividOperateDate", "dividCashPsBeforeTax"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True
            return True
        def get_row_data(self): return ["2026-12-16", "0.5"]
    fake = SimpleNamespace(login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_dividend_data=lambda **kw: (calls.update(query=kw) or Result()),
        logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    rows = fetch_baostock_dividend_year("600000.SH", 2026)
    assert calls["query"] == {"code": "sh.600000", "year": "2026", "yearType": "operate"}
    assert rows[0]["dividCashPsBeforeTax"] == "0.5"
    assert calls["logout"] is True


def test_baostock_year_type_and_security_are_validated():
    with pytest.raises(ValueError, match="year_type"):
        fetch_baostock_dividend_year("600000.SH", 2026, year_type="all")
    with pytest.raises(ValueError, match="exchange suffix"):
        fetch_baostock_dividend_year("600000", 2026)


def test_akshare_requires_known_ex_date_and_uses_detail_only(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        index = [0]
        def to_dict(self, orient): return [{"item": "税前红利", "value": "0.5"}]
    fake = SimpleNamespace(stock_history_dividend_detail=lambda **kw: (calls.update(kw) or Frame()))
    monkeypatch.setitem(sys.modules, "akshare", fake)
    rows = fetch_akshare_dividend_detail("600000.SH", date(2026, 12, 16))
    assert calls == {"symbol": "600000", "indicator": "分红", "date": "2026-12-16"}
    assert rows[0]["source_payload"]["value"] == "0.5"


def test_tqcenter_is_injected_and_accepts_long_date_ranges():
    calls = {}
    def fetch(*args):
        calls["args"] = args
        return [{"Date": "2026-12-16", "Type": 1, "Bonus": 5.0}]
    rows = fetch_tqcenter_dividend_factors(fetch, "600000.SH", date(2026,1,1), date(2026,12,31))
    assert calls == {"args": ("600000.SH", "20260101", "20261231")}
    assert rows[0]["source_payload"]["Bonus"] == 5.0


def test_tqcenter_rejects_duplicate_and_out_of_range_dates():
    with pytest.raises(ValueError, match="duplicate"):
        fetch_tqcenter_dividend_factors(lambda *_: [{"Date":"2026-12-16"},{"Date":"2026-12-16"}],
                                        "600000.SH", START, END)
    with pytest.raises(ValueError, match="outside"):
        fetch_tqcenter_dividend_factors(lambda *_: [{"Date":"2026-12-19"}],
                                        "600000.SH", START, END)


def test_collectors_reject_unbounded_akshare_history_and_accept_multiple_securities():
    collector = AKShareDividendDetailCollector()
    req = CollectionRequest("akshare", "corporate_actions_raw", "ca-ak",
                            security_codes=("600000.SH",))
    with pytest.raises(ValueError, match="known ex_date"):
        collector.collect(req)
    tq = TQCenterDividendCollector(lambda *_: [])
    req = CollectionRequest("tqcenter", "corporate_actions_raw", "ca-tq",
                            security_codes=("600000.SH",), start_date=START, end_date=END)
    assert tq.collect(req) == []
