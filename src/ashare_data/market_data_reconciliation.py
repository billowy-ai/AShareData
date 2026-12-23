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



def audit_stock_daily_coverage(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]],
    *,
    expected_trade_dates: Iterable[date],
    security_ranges: Mapping[str, tuple[date, date | None]],
    calendar_baseline_complete: bool,
    suspension_events: Iterable[Mapping[str, Any]] = (),
    suspension_events_complete: bool = False,
    sample_limit: int = 20,
    include_missing_dates: bool = False,
) -> dict[str, Any]:
    """Audit missing bars against an explicit calendar and PIT security ranges.

    Security validity uses [valid_from, valid_to), where valid_to is exclusive.
    Missing bars are never interpreted as suspension.
    """
    if not isinstance(calendar_baseline_complete, bool):
        raise TypeError("calendar_baseline_complete must be boolean")
    if not isinstance(suspension_events_complete, bool):
        raise TypeError("suspension_events_complete must be boolean")
    if not isinstance(include_missing_dates, bool):
        raise TypeError("include_missing_dates must be boolean")
    if isinstance(sample_limit, bool) or not isinstance(sample_limit, int) or sample_limit < 1:
        raise ValueError("sample_limit must be a positive integer")
    days = list(expected_trade_dates)
    if any(type(day) is not date for day in days):
        raise TypeError("expected_trade_dates must contain date values")
    if len(days) != len(set(days)):
        raise ValueError("expected_trade_dates contains duplicates")
    days = sorted(days)
    if not days:
        raise ValueError("at least one expected trading date is required")
    if not security_ranges:
        raise ValueError("security_ranges cannot be empty")
    if not source_rows:
        raise ValueError("source_rows cannot be empty")

    canonical_ranges = {}
    for code, interval in security_ranges.items():
        if not isinstance(code, str) or "." not in code:
            raise ValueError("security range keys must be canonical security codes")
        base, exchange = code.rsplit(".", 1)
        if security_code(base, exchange) != code:
            raise ValueError(f"non-canonical security code in ranges: {code}")
        if not isinstance(interval, (tuple, list)) or len(interval) != 2:
            raise ValueError(f"security range for {code} must be (valid_from, valid_to)")
        start, end = interval
        if type(start) is not date or (end is not None and type(end) is not date):
            raise TypeError(f"security range dates for {code} must be date values")
        if end is not None and end <= start:
            raise ValueError(f"security range valid_to must be later than valid_from: {code}")
        canonical_ranges[code] = (start, end)

    expected = {
        (code, day)
        for code, (start, end) in canonical_ranges.items()
        for day in days
        if start <= day and (end is None or day < end)
    }
    from .calendar import is_security_suspended
    suspension_rows = list(suspension_events)
    # Only use suspension intervals to reduce the expected-bar denominator
    # when the caller has verified that the suspension baseline is complete.
    # Partial evidence may explain an individual gap, but cannot safely prove
    # that all other missing bars are suspensions.
    suspended = (
        {
            (code, day) for code, day in expected
            if is_security_suspended(suspension_rows, code, day)
        }
        if suspension_events_complete else set()
    )
    expected.difference_update(suspended)
    if not expected:
        raise ValueError("calendar, security ranges and suspensions produce no expected daily bars")

    expected_by_security: dict[str, int] = defaultdict(int)
    for code, _day in expected:
        expected_by_security[code] += 1

    source_reports = {}
    for source, rows in sorted(source_rows.items()):
        if source not in {"baostock", "akshare", "tqcenter", "preferred"}:
            raise ValueError(f"unsupported daily-bars source: {source}")
        observed = set()
        observed_by_security: dict[str, int] = defaultdict(int)
        out_of_scope_by_security: dict[str, int] = defaultdict(int)
        out_of_scope = []
        out_of_scope_count = 0
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("normalized daily-bar rows must be mappings")
            code, day = row.get("security_code"), row.get("trade_date")
            if not isinstance(code, str) or type(day) is not date:
                raise ValueError("daily-bar coverage requires security_code and date trade_date")
            if code not in canonical_ranges or (code, day) not in expected:
                out_of_scope_count += 1
                out_of_scope_by_security[code] += 1
                if len(out_of_scope) < sample_limit:
                    out_of_scope.append({"security_code": code, "trade_date": day.isoformat()})
                continue
            key = (code, day)
            if key in observed:
                raise ValueError(f"duplicate daily bar for {source}: {code} {day}")
            observed.add(key)
            observed_by_security[code] += 1
        missing = expected - observed
        security_coverage = []
        for code in sorted(canonical_ranges):
            expected_count = expected_by_security.get(code, 0)
            observed_count = observed_by_security.get(code, 0)
            missing_count = expected_count - observed_count
            security_item = {
                "security_code": code,
                "expected_rows": expected_count,
                "observed_rows": observed_count,
                "missing_rows": missing_count,
                "out_of_scope_rows": out_of_scope_by_security.get(code, 0),
                "coverage_ratio": round(observed_count / expected_count, 6) if expected_count else None,
            }
            if include_missing_dates:
                security_item["missing_trade_dates"] = [
                    day.isoformat() for missing_code, day in sorted(missing)
                    if missing_code == code
                ]
            security_coverage.append(security_item)
        missing_security_count = sum(item["missing_rows"] > 0 for item in security_coverage)
        fully_missing_security_count = sum(
            item["expected_rows"] > 0 and item["observed_rows"] == 0
            for item in security_coverage
        )
        worst_coverage = sorted(
            (item for item in security_coverage if item["missing_rows"] > 0),
            key=lambda item: (-item["missing_rows"], item["coverage_ratio"], item["security_code"]),
        )[:sample_limit]
        source_reports[source] = {
            "expected_rows": len(expected),
            "observed_rows": len(observed),
            "missing_rows": len(missing),
            "coverage_ratio": round(len(observed) / len(expected), 6),
            "out_of_scope_rows": out_of_scope_count,
            "missing_security_count": missing_security_count,
            "fully_missing_security_count": fully_missing_security_count,
            "security_coverage": security_coverage,
            "worst_coverage_samples": worst_coverage,
            "missing_samples": [
                {"security_code": code, "trade_date": day.isoformat()}
                for code, day in sorted(missing)[:sample_limit]
            ],
            "out_of_scope_samples": out_of_scope,
        }
    has_gaps = any(item["missing_rows"] or item["out_of_scope_rows"] for item in source_reports.values())
    # Report observed data defects before baseline-certainty warnings. A
    # missing bar is a concrete gap even when the suspension history is
    # incomplete; the baseline flags below still explain why the expected set
    # may need refinement, but must not mask an observed coverage failure.
    status = (
        "coverage_gap" if has_gaps
        else ("calendar_baseline_unverified" if not calendar_baseline_complete
              else ("suspension_baseline_unverified" if not suspension_events_complete
                    else "complete"))
    )
    return {
        "report_version": "1.0.0",
        "status": status,
        "expected_start_date": days[0].isoformat(),
        "expected_end_date": days[-1].isoformat(),
        "expected_trade_dates": len(days),
        "expected_securities": len(canonical_ranges),
        "expected_security_date_pairs": len(expected),
        "calendar_baseline_complete": calendar_baseline_complete,
        "suspension_events_complete": suspension_events_complete,
        "suspended_security_date_pairs": len(suspended),
        "absence_means_suspended": False,
        "sources": source_reports,
    }



def select_preferred_stock_daily(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]],
    *,
    priority: tuple[str, ...] = ("tqcenter", "akshare", "baostock"),
    collected_at=None,
) -> list[dict[str, Any]]:
    """Select a preferred daily bar with explicit per-field provenance.

    TQCenter wins when it supplies a non-null field. AKShare and BaoStock fill
    only missing fields. Any differing non-null values are retained in the
    conflict audit; no source observation is modified or discarded.
    """
    import json
    from datetime import datetime, timezone

    fields = ("open", "high", "low", "close", "volume", "turnover")
    if len(set(priority)) != len(priority) or set(source_rows) - set(priority):
        raise ValueError("priority must contain each supplied source exactly once")
    if not source_rows:
        raise ValueError("at least one source is required")
    grouped = defaultdict(dict)
    for source, rows in source_rows.items():
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("normalized daily-bar rows must be mappings")
            code, day = row.get("security_code"), row.get("trade_date")
            if not isinstance(code, str) or "." not in code or type(day) is not date:
                raise ValueError("preferred daily bars require canonical code and date")
            base, exchange = code.rsplit(".", 1)
            if security_code(base, exchange) != code:
                raise ValueError("preferred daily bars require canonical security codes")
            if row.get("source") not in {None, source}:
                raise ValueError("row source does not match source_rows key")
            key = (code, day)
            if source in grouped[key]:
                raise ValueError(f"duplicate daily bar for {source}: {code} {day}")
            grouped[key][source] = row

    timestamp = collected_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    output = []
    for (code, day), observations in sorted(grouped.items()):
        ordered_sources = [source for source in priority if source in observations]
        chosen = {}
        field_sources = {}
        conflicts = []
        for field in fields:
            candidates = [(source, observations[source].get(field)) for source in ordered_sources
                          if observations[source].get(field) is not None]
            chosen[field] = candidates[0][1] if candidates else None
            if candidates:
                field_sources[field] = candidates[0][0]
            distinct = {_comparable(value, field=field) for _, value in candidates}
            if len(distinct) > 1:
                conflicts.append({
                    "field": field,
                    "selected_source": candidates[0][0],
                    "selected_value": str(candidates[0][1]),
                    "observations": {source: str(value) for source, value in candidates},
                })
        contributing = sorted(set(field_sources.values()), key=priority.index)
        status = "conflict" if conflicts else ("supplemented" if len(contributing) > 1 else "single_source")
        output.append({
            "security_code": code, "trade_date": day, **chosen,
            "source_ids_json": json.dumps(ordered_sources, ensure_ascii=False),
            "field_sources_json": json.dumps(field_sources, ensure_ascii=False, sort_keys=True),
            "conflicts_json": json.dumps(conflicts, ensure_ascii=False, sort_keys=True),
            "reconciliation_status": status,
            "selection_policy": ">".join(priority),
            "collected_at": timestamp.astimezone(timezone.utc),
        })
    return output
