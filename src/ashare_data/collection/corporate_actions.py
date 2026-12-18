"""Source-native corporate-action adapters; no provider semantics are fabricated."""
from __future__ import annotations
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any
from .protocol import BaseCollector, CollectionRequest


def _code_parts(code: str) -> tuple[str, str]:
    if not isinstance(code, str) or "." not in code:
        raise ValueError("exactly one security code with exchange suffix is required")
    base, exchange = code.strip().upper().rsplit(".", 1)
    if not base.isdigit() or exchange not in {"SH", "SZ", "BJ"}:
        raise ValueError("security code must use CODE.SH, CODE.SZ or CODE.BJ")
    return base, exchange


def _bounded(code: str, start: date, end: date) -> str:
    _code_parts(code)
    if type(start) is not date or type(end) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start > end:
        raise ValueError("start_date cannot be later than end_date")
    if (end - start).days > 9:
        raise ValueError("corporate-action live sample is limited to 10 calendar days")
    return code.strip().upper()


def _baostock_rows(result: Any, max_rows: int = 1000) -> list[dict[str, Any]]:
    if result.error_code != "0":
        raise RuntimeError(f"BaoStock dividend query failed: {result.error_code} {result.error_msg}")
    rows = []
    while result.next():
        rows.append(dict(zip(result.fields, result.get_row_data())))
        if len(rows) > max_rows:
            raise ValueError(f"BaoStock returned more than {max_rows} rows")
    return rows


def fetch_baostock_dividend_year(code: str, year: int, *, year_type: str = "operate") -> list[dict[str, Any]]:
    """Local annual collection only: BaoStock's dividend endpoint has year granularity."""
    base, exchange = _code_parts(code)
    if not isinstance(year, int) or not 1990 <= year <= 2100:
        raise ValueError("year must be an integer between 1990 and 2100")
    if year_type not in {"report", "operate"}:
        raise ValueError("year_type must be report or operate")
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for dividend collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_dividend_data(code=f"{exchange.lower()}.{base}", year=str(year), yearType=year_type)
        return _baostock_rows(result)
    finally:
        bs.logout()


def fetch_akshare_dividend_detail(code: str, ex_date: date, *, indicator: str = "分红") -> list[dict[str, Any]]:
    """AKShare detail query for one security and one already-known ex-date."""
    base, exchange = _code_parts(code)
    if type(ex_date) is not date:
        raise TypeError("ex_date must be datetime.date")
    if indicator not in {"分红", "配股"}:
        raise ValueError("indicator must be 分红 or 配股")
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for dividend collection") from exc
    try:
        frame = ak.stock_history_dividend_detail(symbol=base, indicator=indicator, date=ex_date.isoformat())
    except Exception as exc:
        raise RuntimeError(f"AKShare dividend detail failed: {type(exc).__name__}: {exc}") from exc
    if frame is None or getattr(frame, "empty", False):
        return []
    if len(frame.index) > 100:
        raise ValueError("AKShare returned more than 100 dividend detail fields")
    return [{"security_code": f"{base}.{exchange}", "requested_ex_date": ex_date.isoformat(),
             "indicator": indicator, "source_payload": row}
            for row in frame.to_dict(orient="records")]


def fetch_tqcenter_dividend_factors(get_divid_factors: Callable[..., Any], code: str,
                                    start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Injected TQCenter query with one security and a maximum ten-day range."""
    canonical = _bounded(code, start_date, end_date)
    if not callable(get_divid_factors):
        raise TypeError("get_divid_factors must be callable")
    frame = get_divid_factors(stock_code=canonical, start_time=start_date.strftime("%Y%m%d"),
                              end_time=end_date.strftime("%Y%m%d"))
    if frame is None:
        return []
    rows = frame.to_dict(orient="records") if hasattr(frame, "to_dict") else list(frame)
    if len(rows) > 100:
        raise ValueError("TQCenter returned more than 100 corporate-action rows")
    output, seen = [], set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise TypeError("TQCenter rows must be mappings")
        raw_date = row.get("Date", row.get("date"))
        if raw_date is None:
            raise ValueError("TQCenter row missing Date")
        day = date.fromisoformat(str(raw_date)[:10])
        if not start_date <= day <= end_date:
            raise ValueError(f"TQCenter ex-date outside requested range: {day}")
        if day in seen:
            raise ValueError(f"TQCenter duplicate ex-date: {day}")
        seen.add(day)
        output.append({"security_code": canonical, "ex_date": day.isoformat(), "source_payload": dict(row)})
    return output


class BaoStockDividendYearCollector(BaseCollector):
    source_id, dataset_name = "baostock", "corporate_actions_raw"
    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match BaoStock dividend collector")
        if len(request.security_codes) != 1:
            raise ValueError("BaoStock dividend collector requires exactly one security")
        return fetch_baostock_dividend_year(request.security_codes[0], request.parameters.get("year"),
                                            year_type=request.parameters.get("year_type", "operate"))


class AKShareDividendDetailCollector(BaseCollector):
    source_id, dataset_name = "akshare", "corporate_actions_raw"
    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare dividend collector")
        if len(request.security_codes) != 1:
            raise ValueError("AKShare dividend collector requires exactly one security")
        ex_date = request.parameters.get("ex_date")
        if type(ex_date) is not date:
            raise ValueError("AKShare requires a known ex_date; unbounded history is not allowed")
        return fetch_akshare_dividend_detail(request.security_codes[0], ex_date,
                                             indicator=request.parameters.get("indicator", "分红"))


class TQCenterDividendCollector(BaseCollector):
    source_id, dataset_name = "tqcenter", "corporate_actions_raw"
    def __init__(self, get_divid_factors: Callable[..., Any]):
        self.get_divid_factors = get_divid_factors
    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter dividend collector")
        if len(request.security_codes) != 1 or request.start_date is None or request.end_date is None:
            raise ValueError("TQCenter requires one security and explicit dates")
        return fetch_tqcenter_dividend_factors(self.get_divid_factors, request.security_codes[0],
                                               request.start_date, request.end_date)
