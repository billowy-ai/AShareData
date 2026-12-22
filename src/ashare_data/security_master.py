"""Security master mapping. No network calls are made by normalization."""
from datetime import date, datetime, timezone
import re

_SUFFIXES = {"SH": "SH", "SZ": "SZ", "BJ": "BJ"}


def security_code(code: str, exchange: str) -> str:
    code = str(code).strip().upper()
    exchange = str(exchange).strip().upper()
    if "." in code:
        code, suffix = code.split(".", 1)
        if suffix != exchange:
            raise ValueError("conflicting exchange")
    if not re.fullmatch(r"\d{6}", code) or exchange not in _SUFFIXES:
        raise ValueError("invalid security code or exchange")
    return f"{code}.{exchange}"


def optional_date(value):
    if value is None or str(value).strip() in ("", "--", "nan", "NaT"):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    value = str(value).strip()
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").date()
    return date.fromisoformat(value)


def normalize_security(row, *, source, exchange, collected_at, status="unknown", security_type="stock"):
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    if status not in {"listed", "delisted", "suspended", "unknown"}:
        raise ValueError("invalid list status")
    if security_type not in {"stock", "index", "fund", "bond", "other", "unknown"}:
        raise ValueError("invalid security type")
    code = security_code(row["code"], exchange)
    return {
        "security_code": code, "security_name": row.get("name"),
        "exchange": code.rsplit(".", 1)[1], "security_type": security_type,
        "security_subtype": None, "currency": "CNY",
        "list_date": optional_date(row.get("list_date")),
        "last_trade_date": optional_date(row.get("last_trade_date")),
        "delisting_date": optional_date(row.get("delisting_date")),
        "delist_reason": row.get("delist_reason"), "list_status": status,
        "source": source, "source_record_id": row.get("source_record_id"),
        "collected_at": collected_at.astimezone(timezone.utc),
    }


def map_akshare_rows(records, *, exchange, columns, collected_at, status="unknown", limit=10):
    if not 1 <= limit <= 10:
        raise ValueError("sample limit must be 1..10")
    from itertools import islice
    rows = list(islice(records, limit + 1))
    if len(rows) > limit:
        raise ValueError("sample exceeds limit")
    return [normalize_security(
        {target: row.get(origin) for target, origin in columns.items()},
        source="akshare", exchange=exchange, collected_at=collected_at, status=status
    ) for row in rows]


def map_tqcenter_record(record, *, exchange, columns, collected_at, status="unknown", security_type="unknown"):
    return normalize_security(
        {target: record.get(origin) for target, origin in columns.items()},
        source="tqcenter", exchange=exchange, collected_at=collected_at, status=status,
        security_type=security_type,
    )


def map_baostock_record(record, *, exchange, columns, collected_at):
    row = {target: record.get(origin) for target, origin in columns.items()}
    provider_status = str(row.pop("status", "")).strip()
    status = {"1": "listed", "0": "delisted"}.get(provider_status, "unknown")
    return normalize_security(
        row, source="baostock", exchange=exchange,
        collected_at=collected_at, status=status,
    )


def map_efinance_record(record, *, exchange, columns, collected_at):
    row = {target: record.get(origin) for target, origin in columns.items()}
    return normalize_security(
        row, source="efinance", exchange=exchange,
        collected_at=collected_at, status="unknown",
    )
