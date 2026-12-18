from datetime import date
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.calendar import (
    BaoStockCalendarCollector, _validate_calendar_scope,
    fetch_baostock_trade_calendar,
)
from ashare_data.collection.protocol import CollectionRequest


def request(start=date(2026, 12, 14), end=date(2026, 12, 18)):
    return CollectionRequest(
        "baostock", "trade_calendar_raw", "calendar-smoke",
        start_date=start, end_date=end,
    )


def test_baostock_calendar_fetch_preserves_source_native_fields_and_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["calendar_date", "is_trading_day"]
        def __init__(self):
            self.rows = iter([
                ["2026-12-14", "1"],
                ["2026-12-15", "1"],
                ["2026-12-16", "1"],
                ["2026-12-17", "1"],
                ["2026-12-18", "1"],
            ])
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
    rows = fetch_baostock_trade_calendar(date(2026, 12, 14), date(2026, 12, 18))
    assert calls["query"] == {"start_date": "2026-12-14", "end_date": "2026-12-18"}
    assert rows[0] == {"calendar_date": "2026-12-14", "is_trading_day": "1"}
    assert "exchange" not in rows[0]
    assert calls["logout"] is True


def test_baostock_calendar_rejects_invalid_rows_and_still_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["calendar_date", "is_trading_day"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True
            return True
        def get_row_data(self): return ["2026-12-19", "1"]
    fake = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_trade_dates=lambda **_: Result(),
        logout=lambda: calls.update(logout=True),
    )
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="outside requested range"):
        fetch_baostock_trade_calendar(date(2026, 12, 14), date(2026, 12, 18))
    assert calls["logout"] is True


def test_calendar_scope_is_strictly_bounded_and_date_only():
    with pytest.raises(ValueError, match="10 calendar days"):
        _validate_calendar_scope(date(2026, 12, 1), date(2026, 12, 11))
    from datetime import datetime
    with pytest.raises(TypeError, match="datetime.date"):
        _validate_calendar_scope(datetime(2026, 12, 1), date(2026, 12, 2))


def test_calendar_collector_requires_explicit_range_and_no_security_codes():
    collector = BaoStockCalendarCollector(fetch_range=lambda *_: [
        {"calendar_date": "2026-12-14", "is_trading_day": "1"}
    ])
    assert collector.collect(request()) == [
        {"calendar_date": "2026-12-14", "is_trading_day": "1"}
    ]
    with pytest.raises(ValueError, match="must not specify security"):
        collector.collect(CollectionRequest(
            "baostock", "trade_calendar_raw", "calendar-symbol",
            start_date=date(2026, 12, 14), end_date=date(2026, 12, 18),
            security_codes=("600000.SH",),
        ))
    with pytest.raises(ValueError, match="requires explicit"):
        collector.collect(CollectionRequest("baostock", "trade_calendar_raw", "calendar-no-range"))
