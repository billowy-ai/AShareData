"""Explicit, offline-by-default security master adapters.

Fetch functions must be supplied by the caller and must support a single-code
request. No library imports, terminal connections or network calls at import.
"""
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from .security_master import map_akshare_rows, map_tqcenter_record, security_code
from .collection import BaseCollector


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
