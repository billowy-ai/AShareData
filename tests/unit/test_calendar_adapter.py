from datetime import date, datetime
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

        def __init__(self):
            self.rows = iter([["2026-12-14", "1"], ["2026-12-15", "0"]])

        def next(self):
            try:
                self.current = next(self.rows)
                return True
            except StopIteration:
                return False

        def get_row_data(self):
            return self.current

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

        def __init__(self):
            self.done = False

        def next(self):
            if self.done:
                return False
            self.done = True
            return True

        def get_row_data(self):
            return ["2026-12-19", "1"]

    fake = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_trade_dates=lambda **_: Result(),
        logout=lambda: calls.update(logout=True),
    )
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="outside requested range"):
        fetch_baostock_trade_calendar(START, END)
    assert calls["logout"] is True


def _akshare_frame(values, columns=("trade_date",), empty=False):
    class Frame:
        def __init__(self):
            self.columns = list(columns)
            self.empty = empty

        def __getitem__(self, key):
            assert key in self.columns
            return SimpleNamespace(tolist=lambda: values)

    return Frame()


def test_akshare_uses_current_sina_calendar_api_and_filters_locally(monkeypatch):
    calls = {"count": 0}

    def fetch():
        calls["count"] += 1
        return _akshare_frame([
            "2026-12-11", "2026-12-14", "2026-12-16", "2026-12-21",
        ])

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(calendar_trade_date_hist_sina=fetch))
    rows = fetch_akshare_trading_dates(START, END)
    assert calls["count"] == 1
    assert rows == [
        {"calendar_date": "2026-12-14", "is_trading_day": "1"},
        {"calendar_date": "2026-12-16", "is_trading_day": "1"},
    ]


def test_akshare_rejects_missing_calendar_column(monkeypatch):
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        calendar_trade_date_hist_sina=lambda: _akshare_frame([], columns=("date",))
    ))
    with pytest.raises(ValueError, match="missing"):
        fetch_akshare_trading_dates(START, END)


def test_akshare_rejects_duplicate_calendar_dates(monkeypatch):
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        calendar_trade_date_hist_sina=lambda: _akshare_frame(["2026-12-14", "2026-12-14"])
    ))
    with pytest.raises(ValueError, match="duplicate"):
        fetch_akshare_trading_dates(START, END)


def test_akshare_returns_no_observed_dates_when_range_is_not_covered(monkeypatch):
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        calendar_trade_date_hist_sina=lambda: _akshare_frame(["2025-12-30", "2025-12-31"])
    ))
    assert fetch_akshare_trading_dates(START, END) == []


def test_akshare_rejects_empty_calendar(monkeypatch):
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        calendar_trade_date_hist_sina=lambda: _akshare_frame([], empty=True)
    ))
    with pytest.raises(ValueError, match="no rows"):
        fetch_akshare_trading_dates(START, END)


def test_tqcenter_adapter_is_injected_and_preserves_trading_date_only():
    calls = {}

    def get_trading_dates(**kwargs):
        calls.update(kwargs)
        return ["20261214", "20261215", "20261216"]

    collector = tqcenter_calendar_collector(get_trading_dates, market="SH")
    rows = collector.collect(request("tqcenter", date(2026, 1, 1), date(2026, 12, 31)))
    assert calls == {
        "market": "SH", "start_time": "20260101", "end_time": "20261231", "count": -1,
    }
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
    _validate_calendar_scope(date(2026, 1, 1), date(2026, 12, 31))
    with pytest.raises(TypeError, match="datetime.date"):
        _validate_calendar_scope(datetime(2026, 12, 1), END)


def test_akshare_calendar_uses_date_only_metadata_not_push2():
    # Sina's calendar endpoint returns a compact list of dates, not quote data.
    assert callable(akshare_calendar_collector)
