"""Cross-source consistency audit for normalized unadjusted stock daily bars.

This module reports agreement and conflicts; it deliberately does not select a
winning provider or overwrite source observations.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterable, Mapping, Any

from .security_master import security_code

_COMPARE_FIELDS = ("open", "high", "low", "close", "volume", "turnover")


def _comparable(value: Any, *, field: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric or None")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be numeric or None") from exc
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def reconcile_stock_daily_sources(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """Compare normalized provider rows by (security_code, trade_date).

    Values are compared after Decimal string conversion, avoiding binary-float
    representation noise. No tolerance is silently applied: unit conversion and
    normalization must happen before this audit. A mismatch is reported with
    per-field, per-source values and is never auto-resolved.
    """
    grouped: dict[tuple[str, Any], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for source_id, rows in source_rows.items():
        if source_id not in {"baostock", "akshare", "tqcenter"}:
            raise ValueError(f"unsupported daily-bars source: {source_id}")
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("normalized daily-bar rows must be mappings")
            code, day = row.get("security_code"), row.get("trade_date")
            if not isinstance(code, str) or not code or type(day) is not date:
                raise ValueError("daily-bar reconciliation requires a canonical security_code and date trade_date")
            if "." not in code:
                raise ValueError("daily-bar reconciliation requires exchange-suffixed security codes")
            base, exchange = code.rsplit(".", 1)
            if security_code(base, exchange) != code:
                raise ValueError("daily-bar reconciliation requires canonical security codes")
            row_source = row.get("source")
            if row_source is not None and row_source != source_id:
                raise ValueError("row source does not match source_rows key")
            key = (code, day)
            if source_id in grouped[key]:
                raise ValueError(f"duplicate daily bar for {source_id}: {code} {day}")
            grouped[key][source_id] = row

    requested_source_ids = sorted(source_rows)
    report: list[dict[str, Any]] = []
    for (code, day), observations in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        source_ids = sorted(observations)
        missing_source_ids = sorted(set(requested_source_ids) - set(source_ids))
        differences = []
        for field in _COMPARE_FIELDS:
            values = {
                source_id: _comparable(observations[source_id].get(field), field=field)
                for source_id in source_ids
            }
            if len(set(values.values())) > 1:
                differences.append({
                    "field": field,
                    "values": {
                        source_id: None if value is None else str(value)
                        for source_id, value in values.items()
                    },
                })
        if len(requested_source_ids) == 1:
            status = "single_source"
        elif differences:
            status = "mismatch"
        elif missing_source_ids:
            status = "coverage_gap"
        else:
            status = "matched"
        observation = {
            "security_code": code,
            "trade_date": day,
            "source_ids": source_ids,
            "comparison_status": status,
            "field_differences": differences,
        }
        if missing_source_ids:
            observation["missing_source_ids"] = missing_source_ids
        report.append(observation)
    return report
