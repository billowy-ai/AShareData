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



def audit_index_daily_coverage(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]], *,
    expected_trade_dates: Iterable[date],
    index_ranges: Mapping[str, tuple[date, date | None]],
    calendar_baseline_complete: bool,
    sample_limit: int = 20,
    include_missing_dates: bool = False,
) -> dict[str, Any]:
    """Audit index/date pairs; unlike stocks, no suspension events excuse missing index bars."""
    if not source_rows:
        raise ValueError("at least one index-daily source is required")
    if isinstance(sample_limit, bool) or not isinstance(sample_limit, int) or sample_limit < 1:
        raise ValueError("sample_limit must be positive")
    if not isinstance(calendar_baseline_complete, bool):
        raise TypeError("calendar_baseline_complete must be boolean")
    if not isinstance(include_missing_dates, bool):
        raise TypeError("include_missing_dates must be boolean")
    requested_dates = list(expected_trade_dates)
    if not requested_dates or any(type(day) is not date for day in requested_dates):
        raise ValueError("expected_trade_dates must contain valid trading dates")
    if len(requested_dates) != len(set(requested_dates)):
        raise ValueError("expected_trade_dates contains duplicates")
    dates = sorted(requested_dates)
    if not index_ranges:
        raise ValueError("index_ranges must be non-empty")
    for code, bounds in index_ranges.items():
        if not isinstance(code, str) or "." not in code or not isinstance(bounds, (tuple, list)) or len(bounds) != 2:
            raise ValueError("index_ranges must map canonical index codes to (valid_from, valid_to)")
        base, exchange = code.rsplit(".", 1)
        if security_code(base, exchange) != code:
            raise ValueError(f"non-canonical index code: {code}")
        start, end = bounds
        if type(start) is not date or (end is not None and type(end) is not date):
            raise ValueError(f"invalid validity bounds for index {code}")
        if end is not None and start >= end:
            raise ValueError(f"invalid half-open validity interval for index {code}")

    expected = {
        (code, day)
        for code, (start, end) in index_ranges.items()
        for day in dates
        if day >= start and (end is None or day < end)
    }
    if not expected:
        raise ValueError("no expected index/date pairs in the requested range")

    expected_by_index: dict[str, int] = defaultdict(int)
    for code, _day in expected:
        expected_by_index[code] += 1

    source_reports = {}
    any_missing = False
    any_out_of_scope = False
    for source, rows in source_rows.items():
        if source not in _SUPPORTED_SOURCES | {"preferred"}:
            raise ValueError(f"unsupported index-daily coverage source: {source}")
        seen = set()
        seen_by_index: dict[str, int] = defaultdict(int)
        out_of_scope_by_index: dict[str, int] = defaultdict(int)
        out_of_scope = []
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("index-daily coverage rows must be mappings")
            code, day = row.get("index_code"), row.get("trade_date")
            if not isinstance(code, str) or type(day) is not date:
                raise ValueError(f"{source} rows require index_code and date trade_date")
            pair = (code, day)
            if pair in seen:
                raise ValueError(f"duplicate index bar for {source}: {code} {day}")
            seen.add(pair)
            if pair not in expected:
                out_of_scope.append(pair)
                out_of_scope_by_index[code] += 1
            else:
                seen_by_index[code] += 1
        missing = expected - seen
        index_coverage = []
        for code in sorted(index_ranges):
            expected_count = expected_by_index.get(code, 0)
            observed_count = seen_by_index.get(code, 0)
            missing_count = expected_count - observed_count
            index_item = {
                "index_code": code,
                "expected_rows": expected_count,
                "observed_rows": observed_count,
                "missing_rows": missing_count,
                "out_of_scope_rows": out_of_scope_by_index.get(code, 0),
                "coverage_ratio": round(observed_count / expected_count, 8) if expected_count else None,
            }
            if include_missing_dates:
                index_item["missing_trade_dates"] = [
                    day.isoformat() for missing_code, day in sorted(missing)
                    if missing_code == code
                ]
            index_coverage.append(index_item)
        missing_index_count = sum(item["missing_rows"] > 0 for item in index_coverage)
        fully_missing_index_count = sum(
            item["expected_rows"] > 0 and item["observed_rows"] == 0
            for item in index_coverage
        )
        any_missing = any_missing or bool(missing)
        any_out_of_scope = any_out_of_scope or bool(out_of_scope)
        source_reports[source] = {
            "expected_rows": len(expected),
            "observed_rows": len(seen),
            "missing_rows": len(missing),
            "out_of_scope_rows": len(out_of_scope),
            "coverage_ratio": round((len(expected)-len(missing))/len(expected), 8),
            "missing_index_count": missing_index_count,
            "fully_missing_index_count": fully_missing_index_count,
            "index_coverage": index_coverage,
            "missing_samples": [
                {"index_code": code, "trade_date": day.isoformat()}
                for code, day in sorted(missing)[:sample_limit]
            ],
            "out_of_scope_samples": [
                {"index_code": code, "trade_date": day.isoformat()}
                for code, day in sorted(out_of_scope)[:sample_limit]
            ],
        }
    if any_missing or any_out_of_scope:
        status = "coverage_gap"
    elif not calendar_baseline_complete:
        status = "calendar_baseline_unverified"
    else:
        status = "complete"
    return {
        "status": status,
        "expected_index_date_pairs": len(expected),
        "expected_indexes": sorted(index_ranges),
        "expected_trade_date_count": len(dates),
        "expected_start_date": dates[0].isoformat(),
        "expected_end_date": dates[-1].isoformat(),
        "calendar_baseline_complete": bool(calendar_baseline_complete),
        "absence_means_suspended": False,
        "sources": source_reports,
    }
