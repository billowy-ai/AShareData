"""Bounded trading-calendar adapters for BaoStock, AKShare and TQCenter.

Provider semantics are deliberately preserved:
- BaoStock returns a common A-share calendar with open and closed flags, no exchange.
- AKShare's bounded index history only proves observed trading dates; absent dates
  are unknown, not closed.
- TQCenter returns trading dates for the requested market (currently SH in the
  documented interface); it likewise does not provide closed-day evidence.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Callable, Mapping

from .protocol import BaseCollector, CollectionRequest


def _validate_calendar_scope(start_date: date, end_date: date) -> None:
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if (end_date - start_date).days > 9:
        raise ValueError("calendar live sample is limited to 10 calendar days")


def _date_text(value: Any) -> str:
    parsed = date.fromisoformat(str(value)[:10])
    return parsed.isoformat()


def fetch_baostock_trade_calendar(start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Fetch BaoStock's common calendar with explicit open/closed flags."""
    _validate_calendar_scope(start_date, end_date)
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live calendar collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_trade_dates(start_date=start_date.isoformat(), end_date=end_date.isoformat())
        if result.error_code != "0":
            raise RuntimeError(f"BaoStock trade-calendar query failed: {result.error_code} {result.error_msg}")
        fields = list(result.fields)
        required = {"calendar_date", "is_trading_day"}
        if not required.issubset(fields):
            raise ValueError(f"BaoStock calendar fields missing: {sorted(required - set(fields))}")
        rows, seen = [], set()
        while result.next():
            values = dict(zip(fields, result.get_row_data()))
            day = date.fromisoformat(str(values["calendar_date"]))
            if not start_date <= day <= end_date:
                raise ValueError(f"BaoStock returned date outside requested range: {day}")
            if day in seen:
                raise ValueError(f"BaoStock returned duplicate calendar date: {day}")
            seen.add(day)
            flag = str(values["is_trading_day"])
            if flag not in {"0", "1"}:
                raise ValueError(f"BaoStock returned invalid is_trading_day: {flag!r}")
            rows.append({"calendar_date": day.isoformat(), "is_trading_day": flag})
            if len(rows) > 10:
                raise ValueError("BaoStock returned more than 10 calendar rows")
        return rows
    finally:
        bs.logout()


def fetch_akshare_trading_dates(
    start_date: date, end_date: date, *, index_symbol: str = "000001",
) -> list[dict[str, Any]]:
    """Use bounded index history to observe trading dates, never infer closed dates."""
    _validate_calendar_scope(start_date, end_date)
    if not isinstance(index_symbol, str) or not index_symbol.isdigit() or len(index_symbol) != 6:
        raise ValueError("AKShare calendar proxy requires an explicit six-digit index_symbol")
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for live calendar collection") from exc
    try:
        frame = ak.index_zh_a_hist(
            symbol=index_symbol, period="daily",
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
        )
    except Exception as exc:
        raise RuntimeError(f"AKShare bounded index-calendar request failed: {type(exc).__name__}: {exc}") from exc
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no index history for calendar proxy {index_symbol}")
    if len(frame.index) > 10:
        raise ValueError("AKShare returned more than 10 calendar rows")
    date_col = "日期"
    if date_col not in frame.columns:
        raise ValueError(f"AKShare index history missing {date_col!r} column")
    rows, seen = [], set()
    for raw in frame[date_col].tolist():
        day = date.fromisoformat(str(raw)[:10])
        if not start_date <= day <= end_date:
            raise ValueError(f"AKShare returned date outside requested range: {day}")
        if day in seen:
            raise ValueError(f"AKShare returned duplicate trading date: {day}")
        seen.add(day)
        rows.append({"calendar_date": day.isoformat(), "is_trading_day": "1"})
    return rows


def tqcenter_calendar_fetcher(
    get_trading_dates: Callable[..., list[Any]], *, market: str = "SH",
) -> Callable[[date, date], list[dict[str, Any]]]:
    """Adapt an injected TQCenter get_trading_dates callable; no desktop app in CI."""
    if not callable(get_trading_dates):
        raise TypeError("get_trading_dates must be callable")
    market = str(market).upper()
    if market != "SH":
        raise ValueError("documented TQCenter get_trading_dates currently supports SH only")

    def fetch(start_date: date, end_date: date) -> list[dict[str, Any]]:
        _validate_calendar_scope(start_date, end_date)
        values = get_trading_dates(
            market=market, start_time=start_date.strftime("%Y%m%d"),
            end_time=end_date.strftime("%Y%m%d"), count=-1,
        )
        if len(values) > 10:
            raise ValueError("TQCenter returned more than 10 trading dates")
        rows, seen = [], set()
        for value in values:
            day = date.fromisoformat(str(value)[:4] + "-" + str(value)[4:6] + "-" + str(value)[6:8]) if len(str(value)) == 8 else date.fromisoformat(str(value)[:10])
            if not start_date <= day <= end_date:
                raise ValueError(f"TQCenter returned date outside requested range: {day}")
            if day in seen:
                raise ValueError(f"TQCenter returned duplicate trading date: {day}")
            seen.add(day)
            rows.append({"calendar_date": day.isoformat(), "is_trading_day": "1"})
        return rows
    return fetch


class _CalendarCollector(BaseCollector):
    dataset_name = "trade_calendar_raw"

    def __init__(self, source_id: str, fetch_range: Callable[[date, date], list[Mapping[str, Any]]]):
        if not callable(fetch_range):
            raise TypeError("fetch_range must be callable")
        self.source_id = source_id
        self.fetch_range = fetch_range

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match calendar collector")
        if request.security_codes:
            raise ValueError("trade-calendar collection must not specify security codes")
        if request.start_date is None or request.end_date is None:
            raise ValueError("trade-calendar collection requires explicit start_date and end_date")
        _validate_calendar_scope(request.start_date, request.end_date)
        rows = self.fetch_range(request.start_date, request.end_date)
        if len(rows) > 10:
            raise ValueError("calendar collector received more than 10 rows")
        return rows


class BaoStockCalendarCollector(_CalendarCollector):
    def __init__(self, fetch_range=fetch_baostock_trade_calendar):
        super().__init__("baostock", fetch_range)


class AKShareCalendarCollector(_CalendarCollector):
    def __init__(self, fetch_range=fetch_akshare_trading_dates):
        super().__init__("akshare", fetch_range)


class TQCenterCalendarCollector(_CalendarCollector):
    def __init__(self, fetch_range: Callable[[date, date], list[Mapping[str, Any]]]):
        super().__init__("tqcenter", fetch_range)


def baostock_calendar_collector(fetch_range=fetch_baostock_trade_calendar):
    return BaoStockCalendarCollector(fetch_range)


def akshare_calendar_collector(fetch_range=fetch_akshare_trading_dates):
    return AKShareCalendarCollector(fetch_range)


def tqcenter_calendar_collector(get_trading_dates, *, market="SH"):
    return TQCenterCalendarCollector(tqcenter_calendar_fetcher(get_trading_dates, market=market))
