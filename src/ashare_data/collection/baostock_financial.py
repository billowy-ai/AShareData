"""BaoStock quarterly financial statements RAW collector."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from .protocol import BaseCollector, CollectionRequest

_METHODS = {
    "query_profit_data", "query_operation_data", "query_growth_data",
    "query_balance_data", "query_cash_flow_data", "query_dupont_data",
}


def _provider_code(code: str) -> str:
    base, exchange = code.rsplit(".", 1)
    if exchange not in {"SH", "SZ"}:
        raise ValueError(f"BaoStock financial API does not support exchange {exchange}")
    return f"{exchange.lower()}.{base}"


def _result_rows(result):
    if getattr(result, "error_code", "0") != "0":
        raise RuntimeError(
            f"BaoStock financial query failed: {getattr(result, 'error_code', '?')} "
            f"{getattr(result, 'error_msg', '')}"
        )
    fields = list(getattr(result, "fields", []))
    if not fields:
        raise ValueError("BaoStock financial result is missing field metadata")
    rows = []
    while result.next():
        values = result.get_row_data()
        if len(values) != len(fields):
            raise ValueError("BaoStock financial row length does not match result fields")
        rows.append(dict(zip(fields, values)))
    return rows


def fetch_baostock_financial_data(
    query_function: Callable[..., Any], security_codes, field_list,
    start_period: date, end_period: date, *,
    query_method: str, max_rows_per_security: int = 10000,
) -> list[dict[str, Any]]:
    if query_method not in _METHODS:
        raise ValueError(f"unsupported BaoStock financial method: {query_method}")
    if not callable(query_function):
        raise TypeError("query_function must be callable")
    codes = tuple(dict.fromkeys(security_codes))
    fields = tuple(dict.fromkeys(str(item).strip() for item in field_list if str(item).strip()))
    if not codes or not fields:
        raise ValueError("security_codes and field_list must be non-empty")
    if type(start_period) is not date or type(end_period) is not date or start_period > end_period:
        raise ValueError("valid report-period bounds are required")
    if isinstance(max_rows_per_security, bool) or not isinstance(max_rows_per_security, int) or max_rows_per_security < 1:
        raise ValueError("max_rows_per_security must be positive")

    output = []
    for canonical in codes:
        provider_code = _provider_code(canonical)
        seen = set()
        count = 0
        for year in range(start_period.year, end_period.year + 1):
            for quarter in range(1, 5):
                result = query_function(code=provider_code, year=year, quarter=quarter)
                for provider_row in _result_rows(result):
                    report_period = date.fromisoformat(str(provider_row.get("statDate"))[:10])
                    if not start_period <= report_period <= end_period:
                        continue
                    announcement = str(provider_row.get("pubDate", "")).strip()
                    if not announcement or announcement in {"None", "nan"}:
                        continue
                    announcement_date = date.fromisoformat(announcement[:10])
                    key = (report_period, announcement_date)
                    if key in seen:
                        raise ValueError(f"duplicate BaoStock financial revision for {canonical}: {key}")
                    seen.add(key)
                    missing = set(fields) - set(provider_row)
                    if missing:
                        raise ValueError(f"BaoStock {query_method} omitted requested fields: {sorted(missing)}")
                    digest = hashlib.sha256(
                        f"{canonical}|{query_method}|{report_period}|{announcement_date}".encode()
                    ).hexdigest()
                    output.append({
                        "security_code": canonical,
                        "report_period": report_period.isoformat(),
                        "announcement_date": announcement_date.isoformat(),
                        "requested_fields": list(fields),
                        "source_payload": provider_row,
                        "source_endpoint": query_method,
                        "source_record_id": f"baostock-financial:{digest}",
                    })
                    count += 1
                    if count > max_rows_per_security:
                        raise ValueError(f"BaoStock financial rows exceed limit for {canonical}")
    return output


class BaoStockFinancialDataCollector(BaseCollector):
    source_id = "baostock"
    dataset_name = "financial_statements_raw"

    def __init__(self, query_functions: Mapping[str, Callable[..., Any]] | None = None,
                 *, login=None, logout=None):
        self.query_functions = query_functions
        self.login = login
        self.logout = logout

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match BaoStock financial collector")
        method = request.parameters.get("query_method")
        if method not in _METHODS:
            raise ValueError(f"unsupported BaoStock financial method: {method}")
        if self.query_functions is None:
            import baostock as bs
            functions = {method: getattr(bs, method)}
            login = bs.login
            logout = bs.logout
        else:
            functions = self.query_functions
            login = self.login or (lambda: type("LoginResult", (), {"error_code":"0","error_msg":""})())
            logout = self.logout or (lambda: None)
        login_result = login()
        if getattr(login_result, "error_code", "0") != "0":
            raise RuntimeError(f"BaoStock login failed: {getattr(login_result, 'error_msg', '')}")
        try:
            yield from fetch_baostock_financial_data(
                functions[method], request.security_codes,
                request.parameters.get("field_list", []),
                request.start_date, request.end_date,
                query_method=method,
                max_rows_per_security=request.parameters.get("max_rows_per_security", 10000),
            )
        finally:
            logout()
