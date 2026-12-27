"""Bounded TQCenter stock, sector and market statistics RAW adapter."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from .protocol import BaseCollector


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return datetime.strptime(text, "%Y%m%d").date()
    return date.fromisoformat(text)


def fetch_tqcenter_statistics(fetch, *, scope, fields, start_date, end_date, codes=(), max_rows=None):
    """Preserve provider Value arrays and dates without guessing metric units.

    A missing response is reported explicitly. An empty series is retained as
    an empty result, and must be assessed by the caller's coverage checks.
    """
    prefixes = {"stock": "GP", "sector": "BK", "market": "SC"}
    if scope not in prefixes or not callable(fetch):
        raise ValueError("valid scope and callable fetch required")
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid date range required")
    if isinstance(fields, (str, bytes)):
        raise TypeError("fields must be a sequence of field names")
    fields = list(fields)
    pattern = re.compile(rf"^{prefixes[scope]}[0-9]{{1,3}}$")
    if not fields or len(set(fields)) != len(fields) or any(
        not isinstance(field, str) or not pattern.fullmatch(field) for field in fields
    ):
        raise ValueError("unique explicit fields matching scope required")
    if isinstance(codes, (str, bytes)):
        raise TypeError("codes must be a sequence")
    codes = list(codes)
    if scope == "market" and codes:
        raise ValueError("market scope does not accept codes")
    if scope != "market" and (not 1 <= len(codes) <= 10 or len(set(codes)) != len(codes)
                              or any(not isinstance(c, str) or not re.fullmatch(
                                  r"\d{6}\.(SH|SZ|BJ)", c) for c in codes)):
        raise ValueError("1..10 unique explicit codes required")
    if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1):
        raise ValueError("max_rows must be a positive integer")
    start_text, end_text = start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")
    # The local capability profile records positional signatures:
    # GP/BK(stock_list, field_list, start_time, end_time);
    # SC(field_list, start_time, end_time).
    if scope == "market":
        payload = fetch(fields, start_text, end_text)
    else:
        payload = fetch(codes, fields, start_text, end_text)
    if payload is None:
        raise ValueError("TQCenter statistics response is missing")
    if not isinstance(payload, Mapping):
        raise TypeError("statistics response must be a mapping")
    groups = {"market": payload} if scope == "market" else payload
    if scope != "market" and set(groups) != set(codes):
        raise ValueError("statistics response codes differ from requested codes")
    rows = []
    for code, metrics in groups.items():
        if not isinstance(metrics, Mapping):
            raise ValueError(f"TQCenter statistics missing for {code}")
        missing_fields = set(fields) - set(metrics)
        unexpected_fields = set(metrics) - set(fields)
        if missing_fields or unexpected_fields:
            raise ValueError(
                f"TQCenter statistics field mismatch for {code}: "
                f"missing={sorted(missing_fields)}, unexpected={sorted(unexpected_fields)}"
            )
        for field, series in metrics.items():
            if field not in fields or not isinstance(series, list):
                raise ValueError("unexpected statistics field or series")
            seen = set()
            for point in series:
                if not isinstance(point, Mapping) or not isinstance(point.get("Value"), list):
                    raise ValueError("statistics point requires Date and Value array")
                day = _day(point.get("Date"))
                if not start_date <= day <= end_date or day in seen:
                    raise ValueError("statistics date outside range or duplicated")
                seen.add(day)
                rows.append({"scope": scope, "code": None if scope == "market" else code,
                             "field": field, "date": day.isoformat(),
                             "values": list(point["Value"]), "source_payload": dict(point)})
                if max_rows is not None and len(rows) > max_rows:
                    raise ValueError(f"TQCenter statistics returned more than {max_rows} rows")
    return sorted(rows, key=lambda r: (r["code"] or "", r["field"], r["date"]))


class TQCenterMarketStatisticsCollector(BaseCollector):
    """Collect dated GP/BK/SC observations through the collection contract."""
    source_id = "tqcenter"
    dataset_name = "market_statistics_raw"

    def __init__(self, client=None, *, initialize_path=None):
        self.client = client
        self.initialize_path = initialize_path

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter statistics collector")
        if request.start_date is None or request.end_date is None:
            raise ValueError("statistics collection requires explicit dates")
        scope = request.parameters.get("scope")
        methods = {"stock": "get_gpjy_value", "sector": "get_bkjy_value",
                   "market": "get_scjy_value"}
        if scope not in methods:
            raise ValueError("scope must be stock, sector or market")
        client = self.client
        if client is None:
            from .tqcenter_client import get_tqcenter_client
            client = get_tqcenter_client(self.initialize_path or __file__)
        return fetch_tqcenter_statistics(
            getattr(client, methods[scope]), scope=scope,
            fields=request.parameters.get("field_list", []),
            start_date=request.start_date, end_date=request.end_date,
            codes=request.security_codes,
            max_rows=request.parameters.get("max_rows"),
        )
