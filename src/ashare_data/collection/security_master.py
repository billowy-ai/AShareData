"""Explicit, offline-by-default security master adapters.

Fetch functions must be supplied by the caller and must support a single-code
request. No library imports, terminal connections or network calls at import.
"""
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from ..security_master import (
    map_akshare_rows, map_baostock_record, map_efinance_record, map_tqcenter_record, security_code,
)
from .protocol import BaseCollector


class SecurityMasterCollector(BaseCollector):
    dataset_name = "security_master"

    def __init__(self, source_id: str, fetch_one: Callable, columns: Mapping[str, str]):
        if source_id not in {"akshare", "baostock", "efinance", "tqcenter"}:
            raise ValueError("unsupported source")
        if "code" not in columns:
            raise ValueError("code column mapping required")
        self.source_id = source_id
        self.fetch_one = fetch_one
        self.columns = dict(columns)

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match collector")
        if not 1 <= len(request.security_codes) <= 10:
            raise ValueError("explicit 1..10 security codes required")
        for code in request.security_codes:
            base, exchange = code.rsplit(".", 1)
            canonical = security_code(base, exchange)
            record = self.fetch_one(canonical)
            if not isinstance(record, Mapping):
                raise TypeError("fetch_one must return one mapping")
            actual = security_code(record[self.columns["code"]], exchange)
            if actual != canonical:
                raise ValueError("source returned a different security")
            yield {**record, "security_code": canonical}


def normalize_record(record, *, source, columns, collected_at=None, status="unknown"):
    code = record["security_code"]
    exchange = code.rsplit(".", 1)[1]
    now = collected_at or datetime.now(timezone.utc)
    if source == "akshare":
        return map_akshare_rows([record], exchange=exchange, columns=columns,
                                collected_at=now, status=status)[0]
    if source == "baostock":
        return map_baostock_record(record, exchange=exchange, columns=columns,
                                   collected_at=now)
    if source == "efinance":
        return map_efinance_record(record, exchange=exchange, columns=columns,
                                   collected_at=now)
    if source == "tqcenter":
        return map_tqcenter_record(record, exchange=exchange, columns=columns,
                                   collected_at=now, status=status)
    raise ValueError("unsupported source")


def fetch_akshare_security(code: str):
    """Fetch one security via AKShare's per-symbol endpoint."""
    canonical = code.strip().upper()
    if "." not in canonical:
        raise ValueError("security code must include exchange suffix")
    base, exchange = canonical.rsplit(".", 1)
    canonical = security_code(base, exchange)

    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for live security-master collection") from exc

    try:
        frame = ak.stock_individual_info_em(symbol=base)
    except Exception as exc:
        raise RuntimeError(
            f"AKShare upstream request failed for {canonical}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no security details for {canonical}")

    info = {}
    for _, row in frame.iterrows():
        item = str(row.get("item", "")).strip()
        if item:
            info[item] = row.get("value")

    source_code = info.get("股票代码")
    if source_code is None or security_code(source_code, exchange) != canonical:
        raise ValueError(f"AKShare response does not match requested security {canonical}")
    name = info.get("股票简称")
    if name is None or not str(name).strip():
        raise ValueError(f"AKShare response has no security name for {canonical}")

    return {
        "代码": str(source_code).strip(),
        "名称": str(name).strip(),
        "上市时间": info.get("上市时间"),
        "行业": info.get("行业"),
    }


def fetch_baostock_security(code: str):
    """Fetch exactly one security using BaoStock's code-filtered basic-info API.

    This deliberately never calls query_stock_basic() without a code.
    """
    canonical = code.strip().upper()
    if "." not in canonical:
        raise ValueError("security code must include exchange suffix")
    base, exchange = canonical.rsplit(".", 1)
    canonical = security_code(base, exchange)

    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live security-master collection") from exc

    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        provider_code = f"{exchange.lower()}.{base}"
        result = bs.query_stock_basic(code=provider_code)
        if result.error_code != "0":
            raise RuntimeError(
                f"BaoStock query failed for {canonical}: "
                f"{result.error_code} {result.error_msg}"
            )
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data())))
            if len(rows) > 1:
                raise ValueError(f"BaoStock returned multiple rows for {canonical}")
        if len(rows) != 1:
            raise ValueError(f"BaoStock returned no security details for {canonical}")

        row = rows[0]
        if str(row.get("code", "")).strip().lower() != provider_code:
            raise ValueError(f"BaoStock response does not match requested security {canonical}")
        if str(row.get("type", "")).strip() != "1":
            raise ValueError(f"BaoStock response is not a common stock: {canonical}")
        name = str(row.get("code_name", "")).strip()
        if not name:
            raise ValueError(f"BaoStock response has no security name for {canonical}")
        return {
            "代码": base,
            "名称": name,
            "上市时间": row.get("ipoDate"),
            "退市时间": row.get("outDate"),
            "状态": row.get("status"),
        }
    finally:
        bs.logout()


def fetch_efinance_security(code: str):
    """Fetch basic information for exactly one code through efinance."""
    canonical = code.strip().upper()
    if "." not in canonical:
        raise ValueError("security code must include exchange suffix")
    base, exchange = canonical.rsplit(".", 1)
    canonical = security_code(base, exchange)
    try:
        import efinance as ef
    except ImportError as exc:
        raise RuntimeError("efinance is required for live security-master collection") from exc
    try:
        info = ef.stock.get_base_info(base)
    except Exception as exc:
        raise RuntimeError(
            f"efinance upstream request failed for {canonical}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    if info is None or getattr(info, "empty", False):
        raise ValueError(f"efinance returned no security details for {canonical}")
    if hasattr(info, "to_dict"):
        info = info.to_dict()
    if not isinstance(info, Mapping):
        raise TypeError("efinance get_base_info must return a Series-like mapping")
    source_code = info.get("股票代码")
    if source_code is None or security_code(source_code, exchange) != canonical:
        raise ValueError(f"efinance response does not match requested security {canonical}")
    name = info.get("股票名称")
    if name is None or not str(name).strip():
        raise ValueError(f"efinance response has no security name for {canonical}")
    return {"代码": str(source_code).strip(), "名称": str(name).strip(),
            "行业": info.get("所处行业")}
