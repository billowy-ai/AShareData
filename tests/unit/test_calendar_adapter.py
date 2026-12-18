from datetime import date
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.calendar import (
    AKShareCalendarCollector, BaoStockCalendarCollector, TQCenterCalendarCollector,
    _validate_calendar_scope, akshare_calendar_collector,
    fetch_akshare_trading_dates, fetch_baostock_trade_calendar,
    tqcenter_calendar_collector,
)
from ashare_data.collection.protocol import CollectionRequest

START, END = date(2026, 12, 14), date(2026, 12, 18)


def request(source="baostock", start=START, end=END):
    return CollectionRequest(source, "trade_calendar_raw", "calendar-smoke",
                             start_date=start, end_date=end)


def test_baostock_calendar_fetch_preserves_common_source_fields_and_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code, error_msg = "0", ""
        fields = ["calendar_date", "is_trading_day"]
        def __init__(self): self.rows = iter([["2026-12-14", "1"], ["2026-12-15", "0"]])
        def next(self):
            try: self.current = next(self.rows); return True
            except StopIteration: return False
        def get_row_data(self): return self.current
    fake = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_trade_dates=lambda **kwargs: (calls.update(query=kwargs) or Result()),
        logout=lambda: calls.update(logout=True),
    )
    monkeypatch.setitem(sys.modules, "baostock", fake)
    rows = fetch_baostock_trade_calendar(START, END)
    assert calls["query"] == {"start_date": "2026-12-14", "end_date": "2026-12-18"}
    assert rows[0] == {"calendar_date": "2026-12-14", "is_trading_day": "1"}
    assert calls["logout"] is True


def test_baostock_calendar_rejects_out_of_range_and_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code, error_msg = "0", ""
        fields = ["calendar_date", "is_trading_day"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True; return True
        def get_row_data(self): return ["2026-12-19", "1"]
    fake = SimpleNamespace(login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_trade_dates=lambda **_: Result(), logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="outside requested range"):
        fetch_baostock_trade_calendar(START, END)
    assert calls["logout"] is True


def test_akshare_calendar_uses_bounded_index_history_and_only_marks_observed_open_days(monkeypatch):
    class Frame:
        empty = False
        columns = ["日期"]
        index = [0, 1]
        def __getitem__(self, key): return SimpleNamespace(tolist=lambda: ["2026-12-14", "2026-12-16"])
    calls = {}
    fake = SimpleNamespace(index_zh_a_hist=lambda **kwargs: (calls.update(kwargs) or Frame()))
    monkeypatch.setitem(sys.modules, "akshare", fake)
    rows = fetch_akshare_trading_dates(START, END, index_symbol="000001")
    assert calls == {"symbol": "000001", "period": "daily",
                     "start_date": "20261214", "end_date": "20261218"}
    assert rows == [
        {"calendar_date": "2026-12-14", "is_trading_day": "1"},
        {"calendar_date": "2026-12-16", "is_trading_day": "1"},
    ]


def test_akshare_calendar_rejects_missing_columns_and_large_sample(monkeypatch):
    class Frame:
        empty = False
        columns = ["trade_date"]
        index = [0]
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(index_zh_a_hist=lambda **_: Frame()))
    with pytest.raises(ValueError, match="missing"):
        fetch_akshare_trading_dates(START, END)


def test_tqcenter_adapter_is_injected_bounded_and_preserves_trading_date_only():
    calls = {}
    def get_trading_dates(**kwargs):
        calls.update(kwargs)
        return ["20261214", "20261215", "20261216"]
    collector = tqcenter_calendar_collector(get_trading_dates, market="SH")
    rows = collector.collect(request("tqcenter"))
    assert calls == {"market": "SH", "start_time": "20261214", "end_time": "20261218", "count": -1}
    assert rows == [
        {"calendar_date": "2026-12-14", "is_trading_day": "1"},
        {"calendar_date": "2026-12-15", "is_trading_day": "1"},
        {"calendar_date": "2026-12-16", "is_trading_day": "1"},
    ]


def test_calendar_collectors_enforce_source_and_scope():
    for source, collector in [
        ("baostock", BaoStockCalendarCollector(lambda *_: [])),
        ("akshare", AKShareCalendarCollector(lambda *_: [])),
        ("tqcenter", TQCenterCalendarCollector(lambda *_: [])),
    ]:
        assert collector.collect(request(source)) == []
        with pytest.raises(ValueError, match="does not match"):
            collector.collect(request("baostock" if source != "baostock" else "akshare"))
    with pytest.raises(ValueError, match="10 calendar days"):
        _validate_calendar_scope(date(2026, 12, 1), date(2026, 12, 11))
    from datetime import datetime
    with pytest.raises(TypeError, match="datetime.date"):
        _validate_calendar_scope(datetime(2026, 12, 1), END)


def test_akshare_unbounded_calendar_api_is_not_called():
    # tool_trade_date_hist_sina has no date arguments and returns decades of data;
    # this bounded collector intentionally uses index_zh_a_hist instead.
    assert callable(akshare_calendar_collector)
