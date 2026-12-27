"""Historical index constituent snapshots with explicit source-date semantics.

This module intentionally stores snapshots, not inferred validity intervals. A
provider's query date and its reported update date are separate fields.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from ..security_master import optional_date
from .protocol import BaseCollector, CollectionRequest


def _index_code(value: str) -> str:
    if not isinstance(value, str) or "." not in value:
        raise ValueError("index_code must use canonical code.exchange format")
    code, exchange = value.rsplit(".", 1)
    if not code.isdigit() or exchange not in {"SH", "SZ", "BJ"}:
        raise ValueError(f"invalid canonical index code: {value!r}")
    return value


def _security_code(value: Any) -> str:
    raw = str(value).strip().upper()
    if "." in raw:
        left, right = raw.rsplit(".", 1)
        if left in {"SH", "SZ", "BJ"} and right.isdigit():
            return f"{right}.{left}"
        if left.isdigit() and right in {"SH", "SZ", "BJ"}:
            return f"{left}.{right}"
    if raw.isdigit() and len(raw) == 6:
        exchange = "SH" if raw.startswith(("5", "6", "9")) else "SZ" if raw.startswith(("0", "1", "2", "3")) else "BJ" if raw.startswith(("4", "8")) else None
        if exchange:
            return f"{raw}.{exchange}"
    raise ValueError(f"invalid constituent security code: {value!r}")


def _weight(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value).replace("%", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid constituent weight: {value!r}") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"constituent weight must be finite and non-negative: {value!r}")
    return result


def normalize_index_constituent_snapshot(
    records: Sequence[Mapping[str, Any]], *, index_code: str, snapshot_date: date,
    source: str, collected_at: datetime | None = None,
    columns: Mapping[str, str] | None = None,
    source_update_date_field: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize one provider snapshot while preserving its reported update date."""
    canonical_index = _index_code(index_code)
    if not isinstance(snapshot_date, date):
        raise TypeError("snapshot_date must be a date")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be non-empty")
    mapping = {
        "security_code": "security_code", "security_name": "security_name",
        "weight": "weight",
    }
    mapping.update(columns or {})
    timestamp = collected_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ValueError("collected_at must be timezone-aware")
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in records:
        if not isinstance(row, Mapping):
            raise TypeError("constituent rows must be mappings")
        code = _security_code(row.get(mapping["security_code"]))
        if code in seen:
            raise ValueError(f"duplicate constituent security in snapshot: {code}")
        seen.add(code)
        name_value = row.get(mapping["security_name"])
        name = str(name_value).strip() if name_value not in (None, "") else None
        update_date = None
        if source_update_date_field:
            update_date = optional_date(row.get(source_update_date_field))
        weight = _weight(row.get(mapping["weight"]))
        output.append({
            "index_code": canonical_index,
            "snapshot_date": snapshot_date,
            "source_update_date": update_date,
            "security_code": code,
            "security_name": name,
            "weight": weight,
            "weight_unit": "provider_native" if weight is not None else None,
            "source": source,
            "collected_at": timestamp,
        })
    if not output:
        raise ValueError(f"{source} returned an empty constituent snapshot for {canonical_index}")
    return sorted(output, key=lambda item: item["security_code"])


class IndexConstituentSnapshotCollector(BaseCollector):
    """Small provider-neutral collector; fetcher receives canonical code/date."""

    dataset_name = "index_constituent_snapshots"

    def __init__(self, source_id: str, fetch_one: Callable, *,
                 columns: Mapping[str, str] | None = None,
                 source_update_date_field: str | None = None):
        if source_id not in {"tqcenter", "baostock", "akshare", "tdx_f10"}:
            raise ValueError(f"unsupported constituent source: {source_id}")
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        self.source_id = source_id
        self.fetch_one = fetch_one
        self.columns = dict(columns or {})
        self.source_update_date_field = source_update_date_field

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match index-constituent collector")
        if not request.security_codes:
            raise ValueError("constituent collection requires one or more index codes")
        raw_snapshot_date = request.parameters.get("snapshot_date")
        snapshot_date = optional_date(raw_snapshot_date)
        if snapshot_date is None:
            raise ValueError("parameters.snapshot_date must be an ISO date")
        if request.start_date != snapshot_date or request.end_date != snapshot_date:
            raise ValueError("collection date bounds must equal the requested snapshot_date")
        for raw_index_code in request.security_codes:
            code = _index_code(raw_index_code)
            rows = self.fetch_one(code, snapshot_date)
            if not rows:
                raise ValueError(f"{self.source_id} returned an empty snapshot for {code}")
            for row in rows:
                if not isinstance(row, Mapping):
                    raise TypeError("provider constituent rows must be mappings")
                yield {**dict(row), "index_code": code, "snapshot_date": snapshot_date.isoformat()}

    def collect_one(self, index_code: str, snapshot_date: date) -> list[dict[str, Any]]:
        canonical = _index_code(index_code)
        rows = self.fetch_one(canonical, snapshot_date)
        return normalize_index_constituent_snapshot(
            rows, index_code=canonical, snapshot_date=snapshot_date,
            source=self.source_id, columns=self.columns,
            source_update_date_field=self.source_update_date_field,
        )


_BAOSTOCK_INDEX_QUERIES = {
    "000300.SH": "query_hs300_stocks",
    "000016.SH": "query_sz50_stocks",
    "000905.SH": "query_zz500_stocks",
}


def fetch_baostock_index_constituents(index_code: str, snapshot_date: date):
    """Fetch BaoStock's dated weekly constituent snapshot (three supported indices)."""
    canonical = _index_code(index_code)
    query_name = _BAOSTOCK_INDEX_QUERIES.get(canonical)
    if not query_name:
        raise ValueError(f"BaoStock historical constituents are unsupported for {canonical}")
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live constituent collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = getattr(bs, query_name)(date=snapshot_date.isoformat())
        if result.error_code != "0":
            raise RuntimeError(f"BaoStock constituent query failed: {result.error_code} {result.error_msg}")
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data())))
        return rows
    finally:
        bs.logout()


def fetch_akshare_current_index_constituents(index_code: str, snapshot_date: date):
    """Fetch latest CSI constituent snapshot; snapshot_date is collection/query date only."""
    canonical = _index_code(index_code)
    from zoneinfo import ZoneInfo
    market_today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    if snapshot_date != market_today:
        raise ValueError(
            "AKShare constituent API is current-snapshot-only; snapshot_date must be "
            "today in Asia/Shanghai and cannot be used for historical backfill"
        )
    base, _ = canonical.rsplit(".", 1)
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for current constituent collection") from exc
    fetcher = getattr(ak, "index_stock_cons_weight_csindex", None)
    if not callable(fetcher):
        raise RuntimeError("AKShare index_stock_cons_weight_csindex is unavailable")
    frame = fetcher(symbol=base)
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned an empty current snapshot for {canonical}")
    # Current API does not accept a historical date; never present snapshot_date
    # as a provider effective/update date.
    return frame.to_dict(orient="records")


def tqcenter_index_constituent_collector(fetch_stocks: Callable, *,
                                         columns: Mapping[str, str] | None = None):
    """Build TQCenter adapter around an injected get_index_stocks wrapper.

    Windows client execution is intentionally deferred; fixtures can validate
    the callable contract without importing the native client.
    """
    return IndexConstituentSnapshotCollector(
        "tqcenter", fetch_stocks, columns=columns,
        source_update_date_field=None,
    )


def baostock_index_constituent_collector():
    return IndexConstituentSnapshotCollector(
        "baostock", fetch_baostock_index_constituents,
        columns={"security_code": "code", "security_name": "code_name"},
        source_update_date_field="updateDate",
    )


def akshare_index_constituent_collector():
    return IndexConstituentSnapshotCollector(
        "akshare", fetch_akshare_current_index_constituents,
        columns={"security_code": "成分券代码", "security_name": "成分券名称",
                 "weight": "权重"},
    )
