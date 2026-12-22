"""Point-in-time security lifecycle and identifier history normalization.

Only explicit source facts are accepted. Missing dates are kept null; dates are
never inferred from current listing status or from one another.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
from typing import Any, Iterable, Mapping

from .security_master import optional_date, security_code

_DATE_FIELDS = {
    "list_date": "listing",
    "last_trade_date": "last_trade",
    "delisting_date": "delisting",
    "termination_date": "termination",
    "delist_date": "delist",
}


def _event_id(security: str, event_type: str, event_date: date, source: str,
              source_record_id: str | None) -> str:
    raw = "|".join((security, event_type, event_date.isoformat(), source,
                    source_record_id or ""))
    return sha256(raw.encode("utf-8")).hexdigest()


def build_lifecycle_events(
    record: Mapping[str, Any], *, source: str,
    source_record_id: str | None = None,
    date_columns: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Create distinct lifecycle facts from explicitly mapped source date fields.

    date_columns maps canonical date field names to source-native keys. By
    default, canonical keys are read directly from record.
    """
    code = record.get("security_code")
    if not isinstance(code, str) or "." not in code:
        raise ValueError("security_code must be canonical CODE.EXCHANGE")
    base, exchange = code.rsplit(".", 1)
    canonical = security_code(base, exchange)
    if not source or not source.strip():
        raise ValueError("source is required")
    mapping = date_columns or {key: key for key in _DATE_FIELDS}
    rows = []
    for field, event_type in _DATE_FIELDS.items():
        source_key = mapping.get(field)
        if not source_key:
            continue
        value = optional_date(record.get(source_key))
        if value is None:
            continue
        rows.append({
            "event_id": _event_id(canonical, event_type, value, source, source_record_id),
            "security_code": canonical,
            "event_type": event_type,
            "event_date": value,
            "announcement_date": optional_date(record.get("announcement_date")),
            "reason": record.get("delist_reason") if event_type in {"delisting", "termination", "delist"} else None,
            "source": source,
            "source_record_id": source_record_id,
            "source_url": record.get("source_url"),
        })
    return rows



def build_baostock_lifecycle_events(
    record: Mapping[str, Any], *, source_record_id: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize BaoStock query_stock_basic IPO/out dates as explicit events.

    Only type=1 rows are accepted. The provider status is deliberately not used
    to invent an outDate: a delisted status without an explicit date stays
    date-unknown. BaoStock's sh./sz. code is converted to CODE.EXCHANGE.
    """
    provider_code = record.get("code")
    if not isinstance(provider_code, str) or "." not in provider_code:
        raise ValueError("BaoStock code must use sh.XXXXXX or sz.XXXXXX")
    exchange_prefix, base = provider_code.strip().lower().split(".", 1)
    exchanges = {"sh": "SH", "sz": "SZ", "bj": "BJ"}
    if exchange_prefix not in exchanges:
        raise ValueError(f"unsupported BaoStock exchange prefix: {exchange_prefix}")
    canonical = security_code(base, exchanges[exchange_prefix])
    if str(record.get("type", "")).strip() != "1":
        raise ValueError("BaoStock lifecycle input must be a stock (type=1)")
    is_a_share = (
        exchange_prefix == "sh" and base.startswith("6")
        or exchange_prefix == "sz" and base.startswith(("0", "3"))
        or exchange_prefix == "bj"
    )
    if not is_a_share:
        return []
    record_id = source_record_id or provider_code.strip().lower()
    return build_lifecycle_events(
        {
            "security_code": canonical,
            "ipoDate": record.get("ipoDate"),
            "outDate": record.get("outDate"),
            "announcement_date": record.get("announcement_date"),
            "delist_reason": record.get("delist_reason"),
            "source_url": record.get("source_url"),
        },
        source="baostock.query_stock_basic",
        source_record_id=record_id,
        date_columns={"list_date": "ipoDate", "delisting_date": "outDate"},
    )


def build_tqcenter_lifecycle_events(
    record: Mapping[str, Any], *, source_record_id: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize TQCenter J_start as a listing fact only.

    IsQuitGP is a current delisting-period flag, not a delisting date or
    termination event, so it is intentionally ignored here.
    """
    code = record.get("security_code")
    if not isinstance(code, str):
        raise ValueError("TQCenter security_code is required")
    return build_lifecycle_events(
        {"security_code": code, "J_start": record.get("J_start")},
        source="tqcenter.get_stock_info_batch",
        source_record_id=source_record_id or code,
        date_columns={"list_date": "J_start"},
    )

def normalize_name_history(
    records: Iterable[Mapping[str, Any]], *, source: str,
    security: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize explicit security-name validity intervals [valid_from, valid_to)."""
    rows = []
    for item in records:
        code = item.get("security_code", security)
        if not isinstance(code, str) or "." not in code:
            raise ValueError("security_code is required")
        base, exchange = code.rsplit(".", 1)
        canonical = security_code(base, exchange)
        name = item.get("security_name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("security_name is required")
        start = optional_date(item.get("valid_from"))
        end = optional_date(item.get("valid_to"))
        if start is None:
            raise ValueError("valid_from is required")
        if end is not None and end <= start:
            raise ValueError("valid_to must be later than valid_from")
        rows.append({
            "security_code": canonical, "security_name": name.strip(),
            "valid_from": start, "valid_to": end,
            "announcement_date": optional_date(item.get("announcement_date")),
            "source": source, "source_record_id": item.get("source_record_id"),
        })
    _ensure_non_overlapping(rows, "security_name_history")
    return rows


def normalize_code_history(records: Iterable[Mapping[str, Any]], *, source: str) -> list[dict[str, Any]]:
    """Normalize explicitly evidenced code-change intervals."""
    rows = []
    for item in records:
        old_code = item.get("security_code")
        new_code = item.get("successor_security_code")
        if not isinstance(old_code, str) or "." not in old_code:
            raise ValueError("security_code is required")
        if not isinstance(new_code, str) or "." not in new_code:
            raise ValueError("successor_security_code is required")
        old_base, old_exchange = old_code.rsplit(".", 1)
        new_base, new_exchange = new_code.rsplit(".", 1)
        old_code = security_code(old_base, old_exchange)
        new_code = security_code(new_base, new_exchange)
        start = optional_date(item.get("valid_from"))
        end = optional_date(item.get("valid_to"))
        if start is None:
            raise ValueError("valid_from is required")
        if end is not None and end <= start:
            raise ValueError("valid_to must be later than valid_from")
        if old_code == new_code:
            raise ValueError("old and successor security codes must differ")
        rows.append({
            "security_code": old_code, "successor_security_code": new_code,
            "valid_from": start, "valid_to": end,
            "announcement_date": optional_date(item.get("announcement_date")),
            "reason": item.get("reason"), "source": source,
            "source_record_id": item.get("source_record_id"),
        })
    _ensure_non_overlapping(rows, "security_code_history")
    return rows


def _ensure_non_overlapping(rows: list[dict[str, Any]], dataset: str) -> None:
    by_security: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_security.setdefault(row["security_code"], []).append(row)
    for code, intervals in by_security.items():
        intervals.sort(key=lambda row: row["valid_from"])
        for previous, current in zip(intervals, intervals[1:]):
            if previous["valid_to"] is None or current["valid_from"] < previous["valid_to"]:
                raise ValueError(f"overlapping {dataset} intervals for {code}")


def security_code_as_of(
    rows: Iterable[Mapping[str, Any]], security_code_value: str, as_of: date,
) -> str | None:
    """Resolve a historical code through explicitly evidenced successor intervals.

    The input is the earliest known code in a succession chain. Each
    security_code_history interval is half-open [valid_from, valid_to). No
    successor is inferred when the source does not provide one.
    """
    if type(as_of) is not date:
        raise TypeError("as_of must be datetime.date")
    if not isinstance(security_code_value, str) or "." not in security_code_value:
        raise ValueError("security_code_value must be canonical CODE.EXCHANGE")
    base, exchange = security_code_value.rsplit(".", 1)
    current = security_code(base, exchange)
    history = list(rows)
    visited = set()
    while True:
        if current in visited:
            raise ValueError(f"cycle in security code history at {current}")
        visited.add(current)
        candidates = [row for row in history if row["security_code"] == current]
        if not candidates:
            return current
        active = [
            row for row in candidates
            if row["valid_from"] <= as_of
            and (row["valid_to"] is None or as_of < row["valid_to"])
        ]
        if len(active) > 1:
            raise ValueError(f"ambiguous security code history at {as_of}: {current}")
        if active:
            return current
        expired = [
            row for row in candidates
            if row["valid_to"] is not None and as_of >= row["valid_to"]
        ]
        if not expired:
            earlier = [row for row in candidates if as_of < row["valid_from"]]
            return None if earlier else current
        latest = max(expired, key=lambda row: row["valid_to"])
        successor = latest.get("successor_security_code")
        if not isinstance(successor, str) or "." not in successor:
            return current
        current = successor


def name_as_of(rows: Iterable[Mapping[str, Any]], security_code_value: str,
               as_of: date) -> str | None:
    """Return the unique name valid at as_of; fail on ambiguous overlaps."""
    if type(as_of) is not date:
        raise TypeError("as_of must be datetime.date")
    matches = [
        row["security_name"] for row in rows
        if row["security_code"] == security_code_value
        and row["valid_from"] <= as_of
        and (row["valid_to"] is None or as_of < row["valid_to"])
    ]
    if len(matches) > 1:
        raise ValueError(f"ambiguous security name at {as_of}: {security_code_value}")
    return matches[0] if matches else None


def build_akshare_delisting_events(
    record: Mapping[str, Any], *, source_record_id: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize official SSE/SZSE delisting-list rows, excluding B shares."""
    endpoint = record.get("_source_endpoint")
    exchange = record.get("_exchange")
    if endpoint not in {"stock_info_sh_delist", "stock_info_sz_delist"}:
        raise ValueError("unsupported AKShare delisting endpoint")
    expected_exchange = "SH" if endpoint == "stock_info_sh_delist" else "SZ"
    if exchange != expected_exchange:
        raise ValueError("AKShare endpoint/exchange mismatch")
    raw_code = (
        record.get("公司代码") or record.get("原公司代码")
        if exchange == "SH" else record.get("证券代码")
    )
    code = str(raw_code or "").strip()
    if not code.isdigit() or len(code) != 6:
        return []
    is_a_share = code.startswith("6") if exchange == "SH" else code.startswith(("0", "3"))
    if not is_a_share:
        return []
    canonical = security_code(code, exchange)
    # SSE currently exposes 暂停上市日期, not a confirmed termination date.
    # Never reinterpret that field as a delisting event.
    delist_date = record.get("终止上市日期") if exchange == "SZ" else None
    native = {
        "security_code": canonical, "listed": record.get("上市日期"),
        "delisted": delist_date,
    }
    return build_lifecycle_events(
        native, source=f"akshare.{endpoint}",
        source_record_id=source_record_id or canonical,
        date_columns={"list_date": "listed", "delisting_date": "delisted"},
    )
