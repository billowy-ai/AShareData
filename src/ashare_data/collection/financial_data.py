"""TQCenter professional financial-data RAW adapter with announcement-date evidence."""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest


_FIELD = re.compile(r"^FN\d{1,3}$", re.IGNORECASE)


def _canonical_code(value: str) -> str:
    if not isinstance(value, str) or "." not in value:
        raise ValueError("security code must include an exchange suffix")
    base, exchange = value.strip().upper().rsplit(".", 1)
    return security_code(base, exchange)


def _parse_financial_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    if isinstance(value, bool):
        raise ValueError("financial dates must not be boolean")
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or not float(value).is_integer():
            raise ValueError(f"invalid financial date: {value!r}")
        value = str(int(value))
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    return date.fromisoformat(text[:10])


def _frame_records(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if getattr(value, "empty", False):
        return []
    if hasattr(value, "to_dict"):
        value = value.to_dict(orient="records")
    if isinstance(value, Mapping):
        value = [value]
    if isinstance(value, (str, bytes)):
        raise TypeError("financial response must contain row records")
    rows = list(value)
    if any(not isinstance(row, Mapping) for row in rows):
        raise TypeError("financial rows must be mappings")
    return [dict(row) for row in rows]


def fetch_tqcenter_financial_data(
    get_financial_data: Callable[..., Any],
    security_codes,
    field_list,
    start_date: date,
    end_date: date | None = None,
    *,
    report_type: str = "announce_time",
    max_rows_per_security: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch professional financial rows, retaining announcement and report dates.

    The API uses zero for empty fields; this adapter preserves those values and
    does not reinterpret zero as NULL or perform metric-unit conversions.
    """
    if not callable(get_financial_data):
        raise TypeError("get_financial_data must be callable")
    if isinstance(security_codes, (str, bytes)):
        raise TypeError("security_codes must be a sequence")
    codes = tuple(_canonical_code(code) for code in security_codes)
    if not 1 <= len(codes) <= 10 or len(set(codes)) != len(codes):
        raise ValueError("financial request requires 1..10 unique explicit securities")
    fields = [str(field).strip().upper() for field in field_list]
    if not fields or any(not _FIELD.fullmatch(field) for field in fields):
        raise ValueError("field_list must contain explicit FN metric codes")
    if len(set(fields)) != len(fields):
        raise ValueError("field_list contains duplicate metric codes")
    if type(start_date) is not date or (end_date is not None and type(end_date) is not date):
        raise TypeError("start_date/end_date must be datetime.date values")
    if end_date is not None and start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if report_type not in {"announce_time", "tag_time"}:
        raise ValueError("report_type must be announce_time or tag_time")
    if max_rows_per_security is not None and (
        isinstance(max_rows_per_security, bool)
        or not isinstance(max_rows_per_security, int)
        or max_rows_per_security < 1
    ):
        raise ValueError("max_rows_per_security must be a positive integer")

    payload = get_financial_data(
        stock_list=list(codes), field_list=fields,
        start_time=start_date.strftime("%Y%m%d"),
        end_time=end_date.strftime("%Y%m%d") if end_date else "",
        report_type=report_type,
    )
    if not isinstance(payload, Mapping):
        raise TypeError("TQCenter get_financial_data must return a code-to-DataFrame mapping")
    by_code = {}
    for raw_code, frame in payload.items():
        canonical = _canonical_code(raw_code)
        if canonical not in codes:
            raise ValueError(f"TQCenter returned an unrequested security: {canonical}")
        if canonical in by_code:
            raise ValueError(f"TQCenter returned duplicate security: {canonical}")
        by_code[canonical] = frame
    missing = set(codes) - set(by_code)
    if missing:
        raise ValueError(f"TQCenter omitted requested securities: {sorted(missing)}")

    output = []
    for code in codes:
        rows = _frame_records(by_code[code])
        if max_rows_per_security is not None and len(rows) > max_rows_per_security:
            raise ValueError(
                f"TQCenter returned more than {max_rows_per_security} financial rows for {code}"
            )
        seen = set()
        for row in rows:
            if "announce_time" not in row or "tag_time" not in row:
                raise ValueError("financial row requires announce_time and tag_time")
            missing_fields = set(fields) - set(row)
            if missing_fields:
                raise ValueError(
                    f"TQCenter financial row omitted requested fields: {sorted(missing_fields)}"
                )
            announcement_date = _parse_financial_date(row["announce_time"])
            report_period = _parse_financial_date(row["tag_time"])
            filter_date = announcement_date if report_type == "announce_time" else report_period
            if filter_date < start_date or (end_date is not None and filter_date > end_date):
                raise ValueError(f"TQCenter financial row outside requested {report_type} range")
            key = (announcement_date, report_period)
            if key in seen:
                raise ValueError(f"TQCenter returned duplicate financial revision for {code}: {key}")
            seen.add(key)
            output.append({
                "security_code": code,
                "report_period": report_period.isoformat(),
                "announcement_date": announcement_date.isoformat(),
                "report_type": report_type,
                "source_endpoint": "get_financial_data",
                "requested_fields": fields,
                "source_payload": row,
            })
    return output


class TQCenterFinancialDataCollector(BaseCollector):
    """RAW collector for TQCenter professional financial statements."""

    source_id = "tqcenter"
    dataset_name = "financial_statements_raw"

    def __init__(self, get_financial_data=None, *, initialize_path=None):
        self.get_financial_data = get_financial_data
        self.initialize_path = initialize_path

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter financial collector")
        fetch = self.get_financial_data
        if fetch is None:
            from .tqcenter_client import get_tqcenter_client
            fetch = get_tqcenter_client(self.initialize_path or __file__).get_financial_data
        return fetch_tqcenter_financial_data(
            fetch, request.security_codes,
            request.parameters.get("field_list", []),
            request.start_date, request.end_date,
            report_type=request.parameters.get("report_type", "announce_time"),
            max_rows_per_security=request.parameters.get("max_rows_per_security"),
        )
