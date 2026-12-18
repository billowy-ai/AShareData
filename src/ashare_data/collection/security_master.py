"""Explicit, offline-by-default security master adapters.

Fetch functions must be supplied by the caller and must support a single-code
request. No library imports, terminal connections or network calls at import.
"""
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from ..security_master import map_akshare_rows, map_tqcenter_record, security_code
from .protocol import BaseCollector


class SecurityMasterCollector(BaseCollector):
    dataset_name = "security_master"

    def __init__(self, source_id: str, fetch_one: Callable, columns: Mapping[str, str]):
        if source_id not in {"akshare", "tqcenter"}:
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
            # Preserve source fields, adding a canonical key for engine scope checks.
            yield {**record, "security_code": canonical}


def normalize_record(record, *, source, columns, collected_at=None, status="unknown"):
    code = record["security_code"]
    exchange = code.rsplit(".", 1)[1]
    now = collected_at or datetime.now(timezone.utc)
    if source == "akshare":
        return map_akshare_rows([record], exchange=exchange, columns=columns,
                                collected_at=now, status=status)[0]
    if source == "tqcenter":
        return map_tqcenter_record(record, exchange=exchange, columns=columns,
                                   collected_at=now, status=status)
    raise ValueError("unsupported source")


def fetch_akshare_security(code: str):
    """Fetch one security via AKShare's per-symbol endpoint.

    AKShare is imported lazily, and this function performs exactly one
    symbol-level request. It never calls a market-wide listing endpoint.
    """
    canonical = code.strip().upper()
    if "." not in canonical:
        raise ValueError("security code must include exchange suffix")
    base, exchange = canonical.rsplit(".", 1)
    canonical = security_code(base, exchange)

    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for live security-master collection") from exc

    frame = ak.stock_individual_info_em(symbol=base)
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no security details for {canonical}")

    # stock_individual_info_em returns a two-column item/value table.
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
