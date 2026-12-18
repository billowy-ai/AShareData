"""Strict normalization for unadjusted A-share daily bars."""
from __future__ import annotations

from datetime import date, datetime, timezone
from math import isfinite
from typing import Any, Iterable, Mapping

from .security_master import optional_date, security_code

_PRICE_FIELDS = ("open", "high", "low", "close")


def _number(value: Any, field: str, *, allow_none: bool = True) -> float | None:
    if value is None or str(value).strip() in {"", "--", "None"}:
        if allow_none:
            return None
        raise ValueError(f"{field} is required")
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric, not boolean")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not isfinite(result):
        raise ValueError(f"{field} must be finite")
    if result < 0:
        raise ValueError(f"{field} cannot be negative")
    return result


def normalize_stock_daily(
    records: Iterable[Mapping[str, Any]], *, security: str, source: str,
    collected_at: datetime, start_date: date, end_date: date,
    columns: Mapping[str, str] | None = None,
    volume_unit: str, turnover_unit: str,
    adjustment: str = "none", max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Normalize bounded raw daily bars into CNY/share, shares and CNY.

    turnover_unit is one of CNY, 10k_CNY; volume_unit is share or lot (100 shares).
    Adjusted provider bars are rejected: the normalized stock_daily dataset is raw.
    """
    if adjustment.lower() not in {"none", "不复权", "raw"}:
        raise ValueError("stock_daily accepts unadjusted bars only")
    if volume_unit not in {"share", "lot"}:
        raise ValueError("volume_unit must be explicitly share or lot")
    if turnover_unit not in {"CNY", "10k_CNY"}:
        raise ValueError("turnover_unit must be explicitly CNY or 10k_CNY")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if max_rows is not None and max_rows < 1:
        raise ValueError("max_rows must be positive or None")
    if not isinstance(collected_at, datetime):
        raise TypeError("collected_at must be a datetime")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    base, exchange = security.rsplit(".", 1)
    canonical = security_code(base, exchange)
    names = {
        "trade_date": "trade_date", "open": "open", "high": "high",
        "low": "low", "close": "close", "volume": "volume",
        "turnover": "turnover", **(columns or {}),
    }
    rows, seen = [], set()
    for raw in records:
        trade_date = optional_date(raw.get(names["trade_date"]))
        if trade_date is None or not start_date <= trade_date <= end_date:
            raise ValueError("bar date is missing or outside requested range")
        if trade_date in seen:
            raise ValueError(f"duplicate daily bar date: {trade_date}")
        seen.add(trade_date)
        prices = {field: _number(raw.get(names[field]), field) for field in _PRICE_FIELDS}
        present = [value for value in prices.values() if value is not None]
        if present and (min(present) <= 0 or prices["high"] is not None and prices["low"] is not None
                        and prices["high"] < prices["low"]):
            raise ValueError("invalid OHLC price relationship")
        if all(prices[field] is not None for field in _PRICE_FIELDS):
            if prices["high"] < max(prices["open"], prices["close"]) or prices["low"] > min(prices["open"], prices["close"]):
                raise ValueError("OHLC high/low do not bound open and close")
        volume = _number(raw.get(names["volume"]), "volume")
        if volume is not None:
            if not volume.is_integer():
                raise ValueError("volume must be an integer quantity")
            volume = int(volume * (100 if volume_unit == "lot" else 1))
        turnover = _number(raw.get(names["turnover"]), "turnover")
        if turnover is not None and turnover_unit == "10k_CNY":
            turnover *= 10000
        rows.append({
            "security_code": canonical, "trade_date": trade_date,
            **prices, "volume": volume, "turnover": turnover,
            "source": source, "source_record_id": raw.get("source_record_id"),
            "collected_at": collected_at.astimezone(timezone.utc),
        })
        if max_rows is not None and len(rows) > max_rows:
            raise ValueError(f"daily-bar result exceeds max_rows={max_rows}")
    return sorted(rows, key=lambda row: row["trade_date"])
