"""Bounded provider adapters for exchange/market trading calendars.

BaoStock exposes a common A-share calendar endpoint with no exchange column.
This adapter deliberately preserves that source-native shape; it does not
invent SH/SZ/BJ identifiers. Exchange-specific assignment belongs in a
separately evidenced normalization step.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .protocol import BaseCollector, CollectionRequest


def _validate_calendar_scope(start_date: date, end_date: date) -> None:
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if (end_date - start_date).days > 9:
        raise ValueError("calendar live sample is limited to 10 calendar days")


def fetch_baostock_trade_calendar(start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Fetch at most ten calendar dates; preserve BaoStock's source semantics."""
    _validate_calendar_scope(start_date, end_date)
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live calendar collection") from exc

    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_trade_dates(
            start_date=start_date.isoformat(), end_date=end_date.isoformat()
        )
        if result.error_code != "0":
            raise RuntimeError(
                f"BaoStock trade-calendar query failed: {result.error_code} {result.error_msg}"
            )
        required = {"calendar_date", "is_trading_day"}
        fields = list(result.fields)
        if not required.issubset(fields):
            raise ValueError(f"BaoStock calendar fields missing: {sorted(required - set(fields))}")
        rows: list[dict[str, Any]] = []
        seen: set[date] = set()
        while result.next():
            values = dict(zip(fields, result.get_row_data()))
            raw_day = values["calendar_date"]
            try:
                parsed_day = date.fromisoformat(str(raw_day))
            except ValueError as exc:
                raise ValueError(f"BaoStock returned invalid calendar_date: {raw_day!r}") from exc
            if not start_date <= parsed_day <= end_date:
                raise ValueError(f"BaoStock returned date outside requested range: {parsed_day}")
            if parsed_day in seen:
                raise ValueError(f"BaoStock returned duplicate calendar date: {parsed_day}")
            seen.add(parsed_day)
            flag = str(values["is_trading_day"])
            if flag not in {"0", "1"}:
                raise ValueError(f"BaoStock returned invalid is_trading_day: {flag!r}")
            rows.append({
                "calendar_date": parsed_day.isoformat(),
                "is_trading_day": flag,
            })
            if len(rows) > 10:
                raise ValueError("BaoStock returned more than 10 calendar rows")
        return rows
    finally:
        bs.logout()


class BaoStockCalendarCollector(BaseCollector):
    """Return source-native common-calendar rows; no exchange is inferred."""

    source_id = "baostock"
    dataset_name = "trade_calendar_raw"

    def __init__(self, fetch_range=fetch_baostock_trade_calendar):
        if not callable(fetch_range):
            raise TypeError("fetch_range must be callable")
        self.fetch_range = fetch_range

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match BaoStock calendar collector")
        if request.security_codes:
            raise ValueError("trade-calendar collection must not specify security codes")
        if request.start_date is None or request.end_date is None:
            raise ValueError("trade-calendar collection requires explicit start_date and end_date")
        _validate_calendar_scope(request.start_date, request.end_date)
        rows = self.fetch_range(request.start_date, request.end_date)
        if len(rows) > 10:
            raise ValueError("calendar collector received more than 10 rows")
        return rows


def baostock_calendar_collector(fetch_range=fetch_baostock_trade_calendar) -> BaoStockCalendarCollector:
    return BaoStockCalendarCollector(fetch_range=fetch_range)
