"""Source-native corporate-action adapters; no provider semantics are fabricated."""
from __future__ import annotations
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any
from .protocol import BaseCollector, CollectionRequest
from ..security_master import optional_date


def _code_parts(code: str) -> tuple[str, str]:
    if not isinstance(code, str) or "." not in code:
        raise ValueError("exactly one security code with exchange suffix is required")
    base, exchange = code.strip().upper().rsplit(".", 1)
    if not base.isdigit() or exchange not in {"SH", "SZ", "BJ"}:
        raise ValueError("security code must use CODE.SH, CODE.SZ or CODE.BJ")
    return base, exchange


def _validated_range(code: str, start: date, end: date) -> str:
    _code_parts(code)
    if type(start) is not date or type(end) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start > end:
        raise ValueError("start_date cannot be later than end_date")
    return code.strip().upper()


def _baostock_rows(result: Any, max_rows: int | None = None) -> list[dict[str, Any]]:
    if result.error_code != "0":
        raise RuntimeError(f"BaoStock dividend query failed: {result.error_code} {result.error_msg}")
    rows = []
    while result.next():
        rows.append(dict(zip(result.fields, result.get_row_data())))
        if max_rows is not None and len(rows) > max_rows:
            raise ValueError(f"BaoStock returned more than {max_rows} rows")
    return rows


def fetch_baostock_dividend_year(code: str, year: int, *, year_type: str = "operate",
                                max_rows: int | None = None) -> list[dict[str, Any]]:
    """Local annual collection only: BaoStock's dividend endpoint has year granularity."""
    base, exchange = _code_parts(code)
    if not isinstance(year, int) or not 1990 <= year <= 2100:
        raise ValueError("year must be an integer between 1990 and 2100")
    if year_type not in {"report", "operate"}:
        raise ValueError("year_type must be report or operate")
    if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows <= 0):
        raise ValueError("max_rows must be a positive integer")
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for dividend collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_dividend_data(code=f"{exchange.lower()}.{base}", year=str(year), yearType=year_type)
        return _baostock_rows(result, max_rows=max_rows)
    finally:
        bs.logout()


def fetch_akshare_dividend_detail(code: str, ex_date: date, *, indicator: str = "分红",
                                 max_rows: int | None = None) -> list[dict[str, Any]]:
    """AKShare detail query for one security and one already-known ex-date."""
    base, exchange = _code_parts(code)
    if type(ex_date) is not date:
        raise TypeError("ex_date must be datetime.date")
    if indicator not in {"分红", "配股"}:
        raise ValueError("indicator must be 分红 or 配股")
    if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows <= 0):
        raise ValueError("max_rows must be a positive integer")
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
    records = frame.to_dict(orient="records")
    if max_rows is not None and len(records) > max_rows:
        raise ValueError(f"AKShare returned more than {max_rows} dividend rows")
    return [{"security_code": f"{base}.{exchange}", "requested_ex_date": ex_date.isoformat(),
             "indicator": indicator, "source_payload": row}
            for row in records]



def fetch_akshare_dividend_history(code: str) -> list[dict[str, Any]]:
    """Fetch all documented CNINFO dividend-history rows for one security."""
    base, exchange = _code_parts(code)
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for dividend-history collection") from exc
    try:
        frame = ak.stock_dividend_cninfo(symbol=base)
    except Exception as exc:
        raise RuntimeError(
            f"AKShare CNINFO dividend history failed for {base}: {type(exc).__name__}: {exc}"
        ) from exc
    if frame is None or getattr(frame, "empty", False):
        return []
    return [
        {"security_code": f"{base}.{exchange}", "source_endpoint": "stock_dividend_cninfo",
         "source_payload": row}
        for row in frame.to_dict(orient="records")
    ]


def fetch_tqcenter_dividend_factors(
    get_divid_factors: Callable[..., Any], code: str,
    start_date: date, end_date: date, *, max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch one security's TQCenter dividend factors as source-native evidence."""
    canonical = _validated_range(code, start_date, end_date)
    if not callable(get_divid_factors):
        raise TypeError("get_divid_factors must be callable")
    if max_rows is not None and (
        isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1
    ):
        raise ValueError("max_rows must be a positive integer")
    frame = get_divid_factors(
        canonical, start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d"),
    )
    if frame is None:
        return []
    if getattr(frame, "empty", False):
        return []
    if hasattr(frame, "to_dict"):
        # The documented DataFrame sample uses Date as its index, not a column.
        if (hasattr(frame, "columns") and "Date" not in frame.columns
                and "date" not in frame.columns and hasattr(frame, "index")):
            frame = frame.reset_index()
        rows = frame.to_dict(orient="records")
    else:
        rows = list(frame)
    if max_rows is not None and len(rows) > max_rows:
        raise ValueError(f"TQCenter returned more than {max_rows} dividend rows")
    output, seen = [], set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise TypeError("TQCenter rows must be mappings")
        raw_date = row.get("Date", row.get("date"))
        if raw_date is None:
            raise ValueError("TQCenter row missing Date")
        if isinstance(raw_date, float) and raw_date.is_integer():
            raw_date = int(raw_date)
        day = optional_date(raw_date)
        if day is None or not start_date <= day <= end_date:
            raise ValueError(f"TQCenter ex-date outside requested range: {day}")
        if day in seen:
            raise ValueError(f"TQCenter duplicate ex-date: {day}")
        seen.add(day)
        output.append({
            "security_code": canonical, "ex_date": day.isoformat(),
            "source_payload": dict(row),
        })
    return output


class BaoStockDividendYearCollector(BaseCollector):
    source_id, dataset_name = "baostock", "corporate_actions_raw"
    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match BaoStock dividend collector")
        if not request.security_codes:
            raise ValueError("BaoStock dividend collector requires at least one security")
        rows = []
        for code in request.security_codes:
            kwargs = {"year_type": request.parameters.get("year_type", "operate")}
            if request.parameters.get("max_rows") is not None:
                kwargs["max_rows"] = request.parameters["max_rows"]
            rows.extend({"security_code": code, **row} for row in fetch_baostock_dividend_year(
                code, request.parameters.get("year"), **kwargs))
        return rows



class AKShareDividendHistoryCollector(BaseCollector):
    """Discover full per-security dividend history through AKShare's CNINFO endpoint."""
    source_id, dataset_name = "akshare", "corporate_actions_raw"

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare dividend-history collector")
        if not request.security_codes:
            raise ValueError("AKShare dividend-history collector requires at least one security")
        rows = []
        for code in request.security_codes:
            rows.extend(fetch_akshare_dividend_history(code))
        return rows


class AKShareDividendDetailCollector(BaseCollector):
    source_id, dataset_name = "akshare", "corporate_actions_raw"
    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare dividend collector")
        if not request.security_codes:
            raise ValueError("AKShare dividend collector requires at least one security")
        ex_date = request.parameters.get("ex_date")
        if type(ex_date) is not date:
            raise ValueError("AKShare detail collection requires a known ex_date per request")
        rows = []
        for code in request.security_codes:
            kwargs = {"indicator": request.parameters.get("indicator", "分红")}
            if request.parameters.get("max_rows") is not None:
                kwargs["max_rows"] = request.parameters["max_rows"]
            rows.extend(fetch_akshare_dividend_detail(code, ex_date, **kwargs))
        return rows


class TQCenterDividendCollector(BaseCollector):
    source_id, dataset_name = "tqcenter", "corporate_actions_raw"

    def __init__(self, get_divid_factors: Callable[..., Any] | None = None,
                 *, initialize_path=None):
        self.get_divid_factors = get_divid_factors
        self.initialize_path = initialize_path

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter dividend collector")
        if not 1 <= len(request.security_codes) <= 10 or request.start_date is None or request.end_date is None:
            raise ValueError("TQCenter requires 1..10 securities and explicit dates")
        fetch = self.get_divid_factors
        if fetch is None:
            from .tqcenter_client import get_tqcenter_client
            fetch = get_tqcenter_client(self.initialize_path or __file__).get_divid_factors
        rows = []
        for code in request.security_codes:
            rows.extend(fetch_tqcenter_dividend_factors(
                fetch, code, request.start_date, request.end_date,
                max_rows=request.parameters.get("max_rows"),
            ))
        return rows
