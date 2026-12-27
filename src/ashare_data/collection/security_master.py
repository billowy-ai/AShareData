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


def normalize_record(record, *, source, columns, collected_at=None, status="unknown", security_type="unknown"):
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
                                   collected_at=now, status=status, security_type=security_type)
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


# TQCenter batch basic-information endpoint (local Windows client only).
TQCENTER_SECURITY_COLUMNS = {"code": "Code", "name": "Name", "list_date": "J_start"}


def fetch_tqcenter_stock_info_batch(
    security_codes,
    *,
    get_stock_info_batch=None,
    initialize_path=None,
    field_list=None,
):
    """Fetch at most ten explicitly requested securities through TQCenter.

    The official batch endpoint returns a mapping from security code to fields.
    This function never enumerates the market and preserves provider fields.
    """
    if isinstance(security_codes, (str, bytes)):
        raise TypeError("security_codes must be a sequence of explicit codes")
    codes = list(security_codes)
    if not 1 <= len(codes) <= 10:
        raise ValueError("TQCenter batch request requires 1..10 explicit security codes")
    canonical = []
    for value in codes:
        if not isinstance(value, str) or "." not in value:
            raise ValueError("each TQCenter security code must include an exchange suffix")
        base, exchange = value.strip().upper().rsplit(".", 1)
        canonical.append(security_code(base, exchange))
    if len(set(canonical)) != len(canonical):
        raise ValueError("TQCenter batch request contains duplicate security codes")

    if get_stock_info_batch is None:
        from .tqcenter_client import get_tqcenter_client
        tq = get_tqcenter_client(initialize_path or __file__)
        get_stock_info_batch = tq.get_stock_info_batch
    if not callable(get_stock_info_batch):
        raise TypeError("get_stock_info_batch must be callable")

    if isinstance(field_list, (str, bytes)):
        raise TypeError("field_list must be a sequence of field names")
    requested_fields = [] if field_list is None else list(field_list)
    if any(not isinstance(field, str) or not field.strip() for field in requested_fields):
        raise ValueError("field_list must contain non-empty strings")
    if len(set(requested_fields)) != len(requested_fields):
        raise ValueError("field_list must not contain duplicate fields")
    # The native batch endpoint identifies securities by the outer mapping key.
    # It does not return Code even when Code is explicitly requested.
    native_fields = [field for field in requested_fields if field != "Code"]
    if requested_fields and "Name" not in native_fields:
        native_fields.append("Name")
    payload = get_stock_info_batch(
        stock_list=canonical, field_list=native_fields, return_df=False,
    )
    if not isinstance(payload, Mapping):
        raise TypeError("TQCenter get_stock_info_batch must return a mapping")
    returned_codes = set()
    rows = []
    for raw_code, raw_record in payload.items():
        if not isinstance(raw_code, str) or "." not in raw_code:
            raise ValueError(f"TQCenter returned an invalid security key: {raw_code!r}")
        base, exchange = raw_code.strip().upper().rsplit(".", 1)
        actual = security_code(base, exchange)
        if actual not in canonical:
            raise ValueError(f"TQCenter returned an unrequested security: {actual}")
        if actual in returned_codes:
            raise ValueError(f"TQCenter returned duplicate security: {actual}")
        if not isinstance(raw_record, Mapping):
            raise TypeError(f"TQCenter record for {actual} must be a mapping")
        missing_fields = [field for field in native_fields if field not in raw_record]
        if missing_fields:
            raise ValueError(
                f"TQCenter record for {actual} omitted requested fields: {missing_fields}"
            )
        error_id = raw_record.get("ErrorId")
        if error_id not in (None, "", 0, "0"):
            raise RuntimeError(f"TQCenter returned ErrorId={error_id!r} for {actual}")
        name = raw_record.get("Name")
        if name is None or not str(name).strip():
            raise ValueError(f"TQCenter record for {actual} has no Name")
        provider_code = raw_record.get("Code")
        if provider_code not in (None, ""):
            try:
                provider_actual = security_code(provider_code, exchange)
            except ValueError as exc:
                raise ValueError(f"TQCenter record identity conflicts with key {actual}") from exc
            if provider_actual != actual:
                raise ValueError(f"TQCenter record identity conflicts with key {actual}")
        returned_codes.add(actual)
        rows.append({**dict(raw_record), "Code": actual.split(".")[0],
                     "security_code": actual})
    missing = set(canonical) - returned_codes
    if missing:
        raise ValueError(f"TQCenter omitted requested securities: {sorted(missing)}")
    by_code = {row["security_code"]: row for row in rows}
    return [by_code[code] for code in canonical]



def fetch_tqcenter_a_share_universe(*, get_stock_list=None, initialize_path=None):
    """Fetch the mainland A-share universe from SH/SZ and BSE stock categories.

    TQCenter market='50' is the Shanghai/Shenzhen A-share category and
    market='53' is the Beijing Stock Exchange category. list_type=1 requests
    code/name records. Other security categories are intentionally excluded.
    """
    if get_stock_list is None:
        from .tqcenter_client import get_tqcenter_client
        tq = get_tqcenter_client(initialize_path or __file__)
        get_stock_list = tq.get_stock_list
    if not callable(get_stock_list):
        raise TypeError("get_stock_list must be callable")

    rows = []
    seen = set()
    for market in ("50", "53"):
        payload = get_stock_list(market=market, list_type=1)
        if not isinstance(payload, (list, tuple)):
            raise TypeError("TQCenter get_stock_list must return a list of code/name mappings")
        if not payload:
            raise ValueError(f"TQCenter returned an empty A-share universe for market={market}")
        for item in payload:
            if not isinstance(item, Mapping):
                raise TypeError("TQCenter stock-list entries must be mappings")
            raw_code = item.get("Code")
            name = item.get("Name")
            if not isinstance(raw_code, str) or not isinstance(name, str) or not name.strip():
                raise ValueError("TQCenter stock-list entry requires string Code and non-empty Name")
            value = raw_code.strip().upper()
            if "." not in value:
                raise ValueError(f"TQCenter stock-list code must include exchange suffix: {raw_code!r}")
            base, exchange = value.rsplit(".", 1)
            canonical = security_code(base, exchange)
            expected_exchange = {"50": {"SH", "SZ"}, "53": {"BJ"}}[market]
            if exchange not in expected_exchange:
                raise ValueError(
                    f"TQCenter market={market} returned out-of-scope exchange code: {canonical}"
                )
            if canonical in seen:
                raise ValueError(f"TQCenter A-share universe contains duplicate code: {canonical}")
            seen.add(canonical)
            rows.append({**dict(item), "Code": base, "security_code": canonical,
                         "universe_market": market, "security_type": "stock"})
    return rows



class TQCenterAShareUniverseCollector(BaseCollector):
    """RAW collector for TQCenter's documented all-A-share stock universe."""

    source_id = "tqcenter"
    dataset_name = "security_universe"

    def __init__(self, get_stock_list=None, *, initialize_path=None):
        self.get_stock_list = get_stock_list
        self.initialize_path = initialize_path

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter A-share universe collector")
        if request.security_codes:
            raise ValueError("A-share universe discovery does not accept explicit security_codes")
        requested_market = str(request.parameters.get("market", "50+53"))
        if requested_market != "50+53":
            raise ValueError("only TQCenter market='50+53' (SH/SZ plus BSE A-shares) is supported")
        return fetch_tqcenter_a_share_universe(
            get_stock_list=self.get_stock_list,
            initialize_path=self.initialize_path,
        )


class TQCenterBatchSecurityMasterCollector(BaseCollector):
    """Bounded RAW collector for the documented TQCenter batch stock-info API."""

    source_id = "tqcenter"
    dataset_name = "security_master"

    def __init__(self, get_stock_info_batch=None, *, initialize_path=None, field_list=None):
        self.get_stock_info_batch = get_stock_info_batch
        self.initialize_path = initialize_path
        self.field_list = field_list

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter security-master collector")
        return fetch_tqcenter_stock_info_batch(
            request.security_codes,
            get_stock_info_batch=self.get_stock_info_batch,
            initialize_path=self.initialize_path,
            field_list=self.field_list,
        )
