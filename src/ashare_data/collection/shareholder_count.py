"""AKShare shareholder-count history RAW adapter."""
from __future__ import annotations

import hashlib
import math
from decimal import Decimal, InvalidOperation
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest


def _json_safe(value: Any):
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item"):
        return _json_safe(value.item())
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return str(value)


def _rows(value: Any):
    if value is None or getattr(value, "empty", False):
        return []
    if hasattr(value, "to_dict"):
        value = value.to_dict(orient="records")
    if isinstance(value, Mapping):
        value = [value]
    if isinstance(value, (str, bytes)):
        raise TypeError("AKShare shareholder detail must be row records")
    return [dict(item) for item in value]


def _day(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    return date.fromisoformat(text[:10])


def fetch_akshare_shareholder_count(
    fetch_one: Callable[[str], Any], security_codes, start_date: date, end_date: date,
    *, max_rows_per_security: int = 10000,
):
    if not callable(fetch_one):
        raise TypeError("fetch_one must be callable")
    if isinstance(security_codes, (str, bytes)):
        raise TypeError("security_codes must be a sequence")
    codes = []
    for raw in security_codes:
        if not isinstance(raw, str) or "." not in raw:
            raise ValueError("security codes must include exchange suffix")
        base, exchange = raw.upper().rsplit(".", 1)
        codes.append(security_code(base, exchange))
    if not codes or len(set(codes)) != len(codes):
        raise ValueError("security_codes must be non-empty and unique")
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid date bounds are required")
    if isinstance(max_rows_per_security, bool) or not isinstance(max_rows_per_security, int) or max_rows_per_security < 1:
        raise ValueError("max_rows_per_security must be positive")
    output = []
    for code in codes:
        rows = _rows(fetch_one(code.split(".", 1)[0]))
        if len(rows) > max_rows_per_security:
            raise ValueError(f"AKShare shareholder history exceeds row limit for {code}")
        seen = set()
        for row in rows:
            required = {"股东户数统计截止日", "股东户数-本次", "股东户数公告日期"}
            missing = required - set(row)
            if missing:
                raise ValueError(f"AKShare shareholder history missing columns: {sorted(missing)}")
            stat_day = _day(row["股东户数统计截止日"])
            announcement_day = _day(row["股东户数公告日期"])
            if not start_date <= stat_day <= end_date:
                continue
            try:
                raw_count = Decimal(str(row["股东户数-本次"]).replace(",", "").strip())
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError(f"invalid shareholder count for {code} on {stat_day}") from exc
            if (not raw_count.is_finite() or raw_count < 0
                    or raw_count != raw_count.to_integral_value()):
                raise ValueError(f"shareholder count must be a non-negative integer for {code} on {stat_day}")
            count = int(raw_count)
            key = (stat_day, announcement_day)
            if key in seen:
                raise ValueError(f"duplicate AKShare shareholder-count row for {code}: {key}")
            seen.add(key)
            source_id = hashlib.sha256(
                f"{code}|{stat_day.isoformat()}|{announcement_day.isoformat()}|{count}".encode()
            ).hexdigest()
            output.append({
                "security_code": code, "observation_date": stat_day.isoformat(),
                "announcement_date": announcement_day.isoformat(),
                "shareholder_count": str(count),
                "source_record_id": f"akshare-gdhs:{source_id}",
                "source_payload": _json_safe(row),
                "source_endpoint": "stock_zh_a_gdhs_detail_em",
            })
    return output


class AKShareShareholderCountCollector(BaseCollector):
    source_id = "akshare"
    dataset_name = "shareholder_count_raw"

    def __init__(self, fetch_one=None):
        self.fetch_one = fetch_one

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare shareholder-count collector")
        fetch = self.fetch_one
        if fetch is None:
            import akshare as ak
            fetcher = getattr(ak, "stock_zh_a_gdhs_detail_em", None)
            if not callable(fetcher):
                raise RuntimeError("AKShare stock_zh_a_gdhs_detail_em is unavailable")
            fetch = lambda symbol: fetcher(symbol=symbol)
        yield from fetch_akshare_shareholder_count(
            fetch, request.security_codes, request.start_date, request.end_date,
            max_rows_per_security=request.parameters.get("max_rows_per_security", 10000),
        )
