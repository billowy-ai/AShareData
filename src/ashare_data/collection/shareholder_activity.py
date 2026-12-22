"""TQCenter GPJY shareholder/activity RAW adapter."""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest

_FIELD = re.compile(r"^GP\d{1,2}$", re.IGNORECASE)


def _canonical_code(value: str) -> str:
    if not isinstance(value, str) or "." not in value:
        raise ValueError("security code must include an exchange suffix")
    base, exchange = value.strip().upper().rsplit(".", 1)
    return security_code(base, exchange)


def _parse_day(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    return date.fromisoformat(text[:10])


def fetch_tqcenter_gpjy_value(
    get_gpjy_value: Callable[..., Any], security_codes, field_list,
    start_date: date, end_date: date, *, max_rows_per_security: int = 100_000,
) -> list[dict[str, Any]]:
    if not callable(get_gpjy_value):
        raise TypeError("get_gpjy_value must be callable")
    if isinstance(security_codes, (str, bytes)):
        raise TypeError("security_codes must be a sequence")
    codes = tuple(_canonical_code(item) for item in security_codes)
    if not 1 <= len(codes) <= 10 or len(set(codes)) != len(codes):
        raise ValueError("GPJY request requires 1..10 unique securities")
    fields = [str(item).strip().upper() for item in field_list]
    if not fields or any(not _FIELD.fullmatch(item) for item in fields):
        raise ValueError("field_list must contain GP numeric field codes")
    if len(fields) != len(set(fields)):
        raise ValueError("field_list contains duplicates")
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid start_date/end_date are required")
    if isinstance(max_rows_per_security, bool) or not isinstance(max_rows_per_security, int) or max_rows_per_security < 1:
        raise ValueError("max_rows_per_security must be positive")

    payload = get_gpjy_value(
        stock_list=list(codes), field_list=fields,
        start_time=start_date.strftime("%Y%m%d"),
        end_time=end_date.strftime("%Y%m%d"),
    )
    if not isinstance(payload, Mapping):
        raise TypeError("TQCenter get_gpjy_value must return a code-to-field mapping")
    by_code = {}
    for raw_code, rows in payload.items():
        canonical = _canonical_code(raw_code)
        if canonical in by_code:
            raise ValueError(f"TQCenter returned duplicate security code: {canonical}")
        by_code[canonical] = rows
    if set(by_code) != set(codes):
        raise ValueError(
            f"TQCenter returned unexpected/missing securities: "
            f"missing={sorted(set(codes)-set(by_code))}, extra={sorted(set(by_code)-set(codes))}"
        )

    output = []
    for code in codes:
        field_payload = by_code[code]
        if not isinstance(field_payload, Mapping):
            raise TypeError(f"GPJY payload for {code} must be a mapping")
        missing = set(fields) - set(field_payload)
        if missing:
            raise ValueError(f"TQCenter omitted requested fields for {code}: {sorted(missing)}")
        count = 0
        for field in fields:
            observations = field_payload[field]
            if not isinstance(observations, (list, tuple)):
                raise TypeError(f"{code} {field} observations must be a list")
            seen_dates = set()
            for observation in observations:
                if not isinstance(observation, Mapping) or "Date" not in observation or "Value" not in observation:
                    raise ValueError(f"{code} {field} observation requires Date and Value")
                day = _parse_day(observation["Date"])
                if not start_date <= day <= end_date:
                    raise ValueError(f"{code} {field} date outside requested range: {day}")
                if day in seen_dates:
                    raise ValueError(f"duplicate GPJY date for {code} {field}: {day}")
                seen_dates.add(day)
                values = observation["Value"]
                if not isinstance(values, (list, tuple)):
                    raise TypeError(f"{code} {field} Value must be a list")
                output.append({
                    "security_code": code, "observation_date": day.isoformat(),
                    "source_field": field, "raw_values": [str(value) for value in values],
                    "source_payload": dict(observation),
                    "source_endpoint": "get_gpjy_value",
                })
                count += 1
                if count > max_rows_per_security:
                    raise ValueError(f"GPJY rows exceed max_rows_per_security for {code}")
    return output


class TQCenterShareholderActivityCollector(BaseCollector):
    source_id = "tqcenter"
    dataset_name = "shareholder_activity_raw"

    def __init__(self, get_gpjy_value=None, *, initialize_path=None):
        self.get_gpjy_value = get_gpjy_value
        self.initialize_path = initialize_path

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter GPJY collector")
        fetch = self.get_gpjy_value
        if fetch is None:
            from .tqcenter_client import get_tqcenter_client
            fetch = get_tqcenter_client(self.initialize_path or __file__).get_gpjy_value
        return fetch_tqcenter_gpjy_value(
            fetch, request.security_codes, request.parameters.get("field_list", []),
            request.start_date, request.end_date,
            max_rows_per_security=request.parameters.get("max_rows_per_security", 100_000),
        )
