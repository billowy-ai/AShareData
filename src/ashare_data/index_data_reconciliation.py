"""Cross-source consistency audit for normalized unadjusted index daily bars."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

from .security_master import security_code

_COMPARE_FIELDS = ("open", "high", "low", "close", "volume", "turnover")
_SUPPORTED_SOURCES = {"baostock", "akshare", "tqcenter"}


def _number(value: Any, field: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric or None")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be numeric or None") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def reconcile_index_daily_sources(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """Compare normalized rows by (index_code, trade_date), without auto-resolution."""
    if not source_rows:
        raise ValueError("at least one source is required")
    grouped: dict[tuple[str, date], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for source_id, rows in source_rows.items():
        if source_id not in _SUPPORTED_SOURCES:
            raise ValueError(f"unsupported index-daily source: {source_id}")
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("normalized index-daily rows must be mappings")
            code, day = row.get("index_code"), row.get("trade_date")
            if not isinstance(code, str) or "." not in code or type(day) is not date:
                raise ValueError("index reconciliation requires canonical index_code and date trade_date")
            base, exchange = code.rsplit(".", 1)
            if security_code(base, exchange) != code:
                raise ValueError("index reconciliation requires canonical index codes")
            if row.get("source") is not None and row["source"] != source_id:
                raise ValueError("row source does not match source_rows key")
            key = (code, day)
            if source_id in grouped[key]:
                raise ValueError(f"duplicate index bar for {source_id}: {code} {day}")
            grouped[key][source_id] = row

    if not grouped:
        raise ValueError("no normalized index-daily observations were supplied")
    requested = sorted(source_rows)
    report = []
    for (code, day), observations in sorted(grouped.items()):
        observed = sorted(observations)
        missing = sorted(set(requested) - set(observed))
        differences = []
        for field in _COMPARE_FIELDS:
            values = {source: _number(observations[source].get(field), field) for source in observed}
            if len(set(values.values())) > 1:
                differences.append({
                    "field": field,
                    "values": {source: None if value is None else str(value)
                               for source, value in values.items()},
                })
        if len(requested) == 1:
            status = "single_source"
        elif differences:
            status = "mismatch"
        elif missing:
            status = "coverage_gap"
        else:
            status = "matched"
        item = {
            "index_code": code, "trade_date": day, "source_ids": observed,
            "comparison_status": status, "field_differences": differences,
        }
        if missing:
            item["missing_source_ids"] = missing
        report.append(item)
    return report



def select_preferred_index_daily(source_rows, *, priority=("tqcenter", "akshare", "baostock"), collected_at=None):
    """Select TQCenter-first index fields and retain per-field source conflicts."""
    from .market_data_reconciliation import select_preferred_stock_daily

    stock_shape = {}
    for source, rows in source_rows.items():
        stock_shape[source] = [
            {**dict(row), "security_code": row.get("index_code")}
            for row in rows
        ]
    selected = select_preferred_stock_daily(
        stock_shape, priority=priority, collected_at=collected_at,
    )
    return [
        {"index_code": row["security_code"], **{
            key: value for key, value in row.items() if key != "security_code"
        }}
        for row in selected
    ]
