"""Normalization for exchange calendars and trading-status event history."""
from __future__ import annotations

from datetime import date, datetime, timezone
from hashlib import sha256
from typing import Any, Iterable, Mapping

from .security_master import optional_date, security_code

_EXCHANGES = {"SH", "SZ", "BJ"}
_STATUS_TYPES = {"suspended", "resumed", "temporary_halt", "other"}


def _bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "OPEN", "open", "交易"):
        return True
    if value in (0, "0", "false", "False", "CLOSED", "closed", "休市"):
        return False
    raise ValueError(f"unsupported is_open value: {value!r}")


def normalize_trade_calendar(
    records: Iterable[Mapping[str, Any]], *, exchange: str, source: str,
    collected_at: datetime, start_date: date, end_date: date,
    date_column: str = "trade_date", open_column: str = "is_open",
    max_rows: int = 4000,
) -> list[dict[str, Any]]:
    """Normalize a strictly bounded exchange calendar; no date is synthesized."""
    exchange = exchange.upper()
    if exchange not in _EXCHANGES:
        raise ValueError("exchange must be SH, SZ or BJ")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if not 1 <= max_rows <= 4000:
        raise ValueError("max_rows must be between 1 and 4000")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    rows = []
    seen = set()
    for raw in records:
        trade_date = optional_date(raw.get(date_column))
        if trade_date is None:
            raise ValueError("calendar record is missing trade_date")
        if not start_date <= trade_date <= end_date:
            raise ValueError(f"calendar date {trade_date} is outside requested range")
        if trade_date in seen:
            raise ValueError(f"duplicate calendar date: {trade_date}")
        seen.add(trade_date)
        rows.append({
            "exchange": exchange, "trade_date": trade_date,
            "is_open": _bool_value(raw.get(open_column)),
            "session_type": raw.get("session_type") or "normal",
            "source": source,
            "collected_at": collected_at.astimezone(timezone.utc),
        })
        if len(rows) > max_rows:
            raise ValueError(f"calendar sample exceeds max_rows={max_rows}")
    return sorted(rows, key=lambda row: row["trade_date"])


def _status_event_id(code: str, status_type: str, effective: date, source: str,
                     record_id: str | None) -> str:
    value = "|".join((code, status_type, effective.isoformat(), source, record_id or ""))
    return sha256(value.encode("utf-8")).hexdigest()


def normalize_trading_status_events(
    records: Iterable[Mapping[str, Any]], *, source: str,
    collected_at: datetime, security_code_value: str | None = None,
    max_rows: int = 100,
) -> list[dict[str, Any]]:
    """Normalize explicit suspend/resume events without inferring from missing bars."""
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    if not 1 <= max_rows <= 100:
        raise ValueError("max_rows must be between 1 and 100")
    expected = None
    if security_code_value:
        base, exchange = security_code_value.rsplit(".", 1)
        expected = security_code(base, exchange)
    rows = []
    seen = set()
    for raw in records:
        code = raw.get("security_code", expected)
        if not isinstance(code, str) or "." not in code:
            raise ValueError("security_code is required")
        base, exchange = code.rsplit(".", 1)
        code = security_code(base, exchange)
        if expected and code != expected:
            raise ValueError("trading-status response contains a different security")
        status_type = str(raw.get("status_type", "")).strip().lower()
        if status_type not in _STATUS_TYPES:
            raise ValueError(f"unsupported status_type: {status_type}")
        effective = optional_date(raw.get("effective_date"))
        if effective is None:
            raise ValueError("effective_date is required")
        end = optional_date(raw.get("end_date"))
        if end is not None and end <= effective:
            raise ValueError("end_date must be later than effective_date")
        record_id = raw.get("source_record_id")
        event_id = _status_event_id(code, status_type, effective, source, record_id)
        if event_id in seen:
            raise ValueError(f"duplicate trading-status event: {event_id}")
        seen.add(event_id)
        rows.append({
            "event_id": event_id, "security_code": code,
            "status_type": status_type,
            "announcement_date": optional_date(raw.get("announcement_date")),
            "effective_date": effective, "end_date": end,
            "reason": raw.get("reason"), "source": source,
            "source_record_id": record_id,
            "collected_at": collected_at.astimezone(timezone.utc),
        })
        if len(rows) > max_rows:
            raise ValueError(f"trading-status sample exceeds max_rows={max_rows}")
    return sorted(rows, key=lambda row: (row["effective_date"], row["event_id"]))


def is_exchange_open(calendar_rows: Iterable[Mapping[str, Any]], exchange: str,
                     trade_date: date) -> bool | None:
    matches = [row["is_open"] for row in calendar_rows
               if row["exchange"] == exchange.upper() and row["trade_date"] == trade_date]
    if len(matches) > 1:
        raise ValueError("ambiguous exchange calendar date")
    return matches[0] if matches else None


def is_security_suspended(events: Iterable[Mapping[str, Any]], security_code_value: str,
                          as_of: date) -> bool | None:
    """Return suspension state from explicit suspend/resume events; unknown if no evidence."""
    relevant = [row for row in events
                if row["security_code"] == security_code_value
                and row["effective_date"] <= as_of
                and row["status_type"] in {"suspended", "resumed"}]
    if not relevant:
        return None
    latest = max(relevant, key=lambda row: (row["effective_date"], row["event_id"]))
    return latest["status_type"] == "suspended"
