"""TQCenter share-capital RAW adapters.

Provider documentation exposes daily total/float capital values but does not
specify their unit or full historical revision semantics. This module therefore
preserves provider payloads and never normalizes Zgb/Ltgb into shares or lots.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest


def _canonical_code(value: str) -> str:
    if not isinstance(value, str) or "." not in value:
        raise ValueError("security code must include an exchange suffix")
    base, exchange = value.strip().upper().rsplit(".", 1)
    return security_code(base, exchange)


def _date_value(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    if isinstance(value, bool):
        raise ValueError("TQCenter share-capital Date must not be boolean")
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or not float(value).is_integer():
            raise ValueError(f"invalid TQCenter share-capital Date: {value!r}")
        value = str(int(value))
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    return date.fromisoformat(text[:10])


def _records(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if hasattr(payload, "to_dict"):
        try:
            payload = payload.to_dict(orient="records")
        except TypeError:
            payload = payload.to_dict()
    if isinstance(payload, Mapping):
        payload = [payload]
    if isinstance(payload, (str, bytes)):
        raise TypeError("TQCenter share-capital response must contain records")
    rows = list(payload)
    if any(not isinstance(row, Mapping) for row in rows):
        raise TypeError("TQCenter share-capital rows must be mappings")
    return [dict(row) for row in rows]


def _envelope_rows(payload: Any, *, code: str, start: date | None = None,
                   end: date | None = None, max_rows: int | None = None,
                   endpoint: str, expected_dates: set[date] | None = None) -> list[dict[str, Any]]:
    if max_rows is not None and (
        isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1
    ):
        raise ValueError("max_rows must be a positive integer")
    rows = _records(payload)
    if max_rows is not None and len(rows) > max_rows:
        raise ValueError(f"TQCenter returned more than {max_rows} share-capital rows")
    output, seen = [], set()
    for row in rows:
        if not {"Date", "Zgb", "Ltgb"}.issubset(row):
            raise ValueError("TQCenter share-capital row requires Date, Zgb and Ltgb")
        day = _date_value(row["Date"])
        if expected_dates is not None and day not in expected_dates:
            raise ValueError(f"TQCenter returned an unrequested share-capital date: {day}")
        if (start is not None and day < start) or (end is not None and day > end):
            raise ValueError(f"TQCenter share-capital date outside requested range: {day}")
        if day in seen:
            raise ValueError(f"TQCenter returned duplicate share-capital date: {day}")
        seen.add(day)
        for field in ("Zgb", "Ltgb"):
            value = row[field]
            if isinstance(value, bool):
                raise ValueError(f"TQCenter {field} must be numeric")
            try:
                numeric = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"TQCenter {field} must be numeric") from exc
            if not math.isfinite(numeric) or numeric < 0:
                raise ValueError(f"TQCenter {field} must be finite and non-negative")
        output.append({
            "security_code": code,
            "share_capital_date": day.isoformat(),
            "source_endpoint": endpoint,
            "source_payload": row,
        })
    return sorted(output, key=lambda item: item["share_capital_date"])


def fetch_tqcenter_share_capital_by_date(
    get_gb_info_by_date: Callable[..., Any],
    code: str,
    start_date: date,
    end_date: date,
    *,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch one security's documented daily share-capital range as RAW evidence."""
    canonical = _canonical_code(code)
    if not callable(get_gb_info_by_date):
        raise TypeError("get_gb_info_by_date must be callable")
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    payload = get_gb_info_by_date(
        stock_code=canonical,
        start_date=start_date.strftime("%Y%m%d"),
        end_date=end_date.strftime("%Y%m%d"),
    )
    return _envelope_rows(
        payload, code=canonical, start=start_date, end=end_date,
        max_rows=max_rows, endpoint="get_gb_info_by_date",
    )


def fetch_tqcenter_share_capital_on_dates(
    get_gb_info: Callable[..., Any],
    code: str,
    date_list,
    *,
    count: int | None = None,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch one security's share capital on an explicit ascending date list."""
    canonical = _canonical_code(code)
    if not callable(get_gb_info):
        raise TypeError("get_gb_info must be callable")
    if date_list is None:
        raise ValueError("date_list is required for selected-date queries")
    dates = list(date_list)
    if not dates or any(type(day) is not date for day in dates):
        raise ValueError("date_list must contain explicit datetime.date values")
    if dates != sorted(set(dates)):
        raise ValueError("date_list must be unique and ascending")
    requested_count = len(dates) if count is None else count
    if isinstance(requested_count, bool) or not isinstance(requested_count, int):
        raise ValueError("count must be an integer")
    if not 1 <= requested_count <= len(dates):
        raise ValueError("count must be between 1 and len(date_list)")
    payload = get_gb_info(
        stock_code=canonical,
        date_list=[day.strftime("%Y%m%d") for day in dates],
        count=requested_count,
    )
    return _envelope_rows(
        payload, code=canonical, start=dates[0], end=dates[-1],
        max_rows=max_rows, endpoint="get_gb_info",
        expected_dates=set(dates),
    )


class TQCenterShareCapitalCollector(BaseCollector):
    """RAW collector for the two documented TQCenter share-capital queries."""

    source_id = "tqcenter"
    dataset_name = "share_capital_raw"

    def __init__(self, *, get_gb_info_by_date=None, get_gb_info=None,
                 initialize_path=None):
        self.get_gb_info_by_date = get_gb_info_by_date
        self.get_gb_info = get_gb_info
        self.initialize_path = initialize_path

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter share-capital collector")
        if not 1 <= len(request.security_codes) <= 10:
            raise ValueError("share-capital collection requires 1..10 explicit securities")
        mode = request.parameters.get("query_mode", "range")
        max_rows = request.parameters.get("max_rows")
        if mode == "range":
            if request.start_date is None or request.end_date is None:
                raise ValueError("range query requires explicit start_date and end_date")
            fetch = self.get_gb_info_by_date
            if fetch is None:
                from .tqcenter_client import get_tqcenter_client
                fetch = get_tqcenter_client(self.initialize_path or __file__).get_gb_info_by_date
            return [
                row
                for code in request.security_codes
                for row in fetch_tqcenter_share_capital_by_date(
                    fetch, code, request.start_date, request.end_date,
                    max_rows=max_rows,
                )
            ]
        if mode == "dates":
            dates = request.parameters.get("date_list")
            fetch = self.get_gb_info
            if fetch is None:
                from .tqcenter_client import get_tqcenter_client
                fetch = get_tqcenter_client(self.initialize_path or __file__).get_gb_info
            return [
                row
                for code in request.security_codes
                for row in fetch_tqcenter_share_capital_on_dates(
                    fetch, code, dates, count=request.parameters.get("count"),
                    max_rows=max_rows,
                )
            ]
        raise ValueError("query_mode must be range or dates")
