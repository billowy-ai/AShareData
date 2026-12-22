"""AKShare/Sina three-statement financial RAW collector."""
from __future__ import annotations

import hashlib
import math
from decimal import Decimal
from collections.abc import Mapping
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from .protocol import BaseCollector, CollectionRequest

_STATEMENTS = {
    "balance": "资产负债表",
    "income": "利润表",
    "cashflow": "现金流量表",
}


def _provider_symbol(code: str) -> str:
    base, exchange = code.rsplit(".", 1)
    if exchange not in {"SH", "SZ"}:
        raise ValueError(f"AKShare Sina financial API does not support {exchange}")
    return f"{exchange.lower()}{base}"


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


def _day(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    return date.fromisoformat(text[:10])


def _rows(value: Any):
    if value is None or getattr(value, "empty", False):
        return []
    if hasattr(value, "to_dict"):
        value = value.to_dict(orient="records")
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, (str, bytes)):
        raise TypeError("AKShare financial result must be row records")
    return [dict(item) for item in value]


def fetch_akshare_financial_data(
    fetch_one: Callable[..., Any], security_codes, field_list,
    start_period: date, end_period: date, *, statement: str,
    max_rows_per_security: int = 10000,
):
    if statement not in _STATEMENTS:
        raise ValueError(f"unsupported AKShare financial statement: {statement}")
    if not callable(fetch_one):
        raise TypeError("fetch_one must be callable")
    fields = tuple(dict.fromkeys(str(item).strip() for item in field_list if str(item).strip()))
    if not fields:
        raise ValueError("field_list must be non-empty")
    if type(start_period) is not date or type(end_period) is not date or start_period > end_period:
        raise ValueError("valid report-period bounds are required")
    if isinstance(max_rows_per_security, bool) or not isinstance(max_rows_per_security, int) or max_rows_per_security < 1:
        raise ValueError("max_rows_per_security must be positive")
    output = []
    codes = tuple(dict.fromkeys(security_codes))
    for code in codes:
        provider_symbol = _provider_symbol(code)
        rows = _rows(fetch_one(symbol=provider_symbol, indicator=_STATEMENTS[statement]))
        if len(rows) > max_rows_per_security:
            raise ValueError(f"AKShare financial rows exceed limit for {code}")
        seen = set()
        for row in rows:
            if "报告日" not in row or "公告日期" not in row:
                raise ValueError("AKShare Sina financial response requires 报告日 and 公告日期")
            report_period = _day(row["报告日"])
            if not start_period <= report_period <= end_period:
                continue
            announcement = str(row["公告日期"]).strip()
            if not announcement or announcement in {"None", "nan", "NaT"}:
                continue
            announcement_date = _day(announcement)
            key = (report_period, announcement_date)
            if key in seen:
                raise ValueError(f"duplicate AKShare financial revision for {code}: {key}")
            seen.add(key)
            missing = set(fields) - set(row)
            if missing:
                raise ValueError(f"AKShare financial response omitted mapped fields: {sorted(missing)}")
            digest = hashlib.sha256(
                f"{code}|{statement}|{report_period}|{announcement_date}".encode()
            ).hexdigest()
            output.append({
                "security_code": code, "report_period": report_period.isoformat(),
                "announcement_date": announcement_date.isoformat(),
                "requested_fields": list(fields), "source_payload": _json_safe(row),
                "source_endpoint": "stock_financial_report_sina",
                "source_record_id": f"akshare-financial:{digest}",
            })
    return output


class AKShareFinancialDataCollector(BaseCollector):
    source_id = "akshare"
    dataset_name = "financial_statements_raw"

    def __init__(self, fetch_one=None):
        self.fetch_one = fetch_one

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare financial collector")
        fetch = self.fetch_one
        if fetch is None:
            import akshare as ak
            fetch = ak.stock_financial_report_sina
        yield from fetch_akshare_financial_data(
            fetch, request.security_codes, request.parameters.get("field_list", []),
            request.start_date, request.end_date,
            statement=request.parameters.get("statement"),
            max_rows_per_security=request.parameters.get("max_rows_per_security", 10000),
        )
