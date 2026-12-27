"""Point-in-time financial fact reconciliation and coverage audit.

Source priority is explicit: TQCenter first, AKShare second, BaoStock third.
All source observations and conflicts remain visible in the returned records.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

DEFAULT_SOURCE_PRIORITY = ("tqcenter", "akshare", "baostock", "efinance", "cninfo")


def _aware(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _as_date(value: Any, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{field} must be datetime.date")
    return value


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("financial metric_value must be numeric or null") from exc
    if not result.is_finite():
        raise ValueError("financial metric_value must be finite")
    return result


def _logical_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        row["security_code"], row["report_period"], row["statement_type"],
        row["metric_code"], row.get("consolidation_scope"),
    )


def _semantic_signature(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _decimal(row.get("metric_value")), row.get("unit"), row.get("currency"),
        row.get("announcement_date"), row.get("statement_type"),
        row.get("consolidation_scope"),
    )


def reconcile_financial_facts_as_of(
    records: Iterable[Mapping[str, Any]],
    as_of: datetime,
    *,
    source_priority: Sequence[str] = DEFAULT_SOURCE_PRIORITY,
) -> list[dict[str, Any]]:
    """Select PIT facts with explicit source priority and conflict preservation.

    Latest revision is selected independently within each source first. Then
    TQCenter/AKShare/BaoStock priority is applied. A null preferred value may be
    supplemented by the next source. Different units/currencies or values are
    reported as conflicts; no source observation is silently discarded.
    """
    cutoff = _aware(as_of, "as_of")
    priorities = tuple(source_priority)
    if not priorities or any(not isinstance(item, str) or not item.strip() for item in priorities):
        raise ValueError("source_priority must contain non-empty source IDs")
    if len(set(priorities)) != len(priorities):
        raise ValueError("source_priority must not contain duplicates")

    grouped: dict[tuple[Any, ...], dict[str, list[Mapping[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for index, row in enumerate(records):
        if not isinstance(row, Mapping):
            raise TypeError(f"financial fact {index} must be a mapping")
        required = (
            "security_code", "report_period", "statement_type", "metric_code",
            "source", "available_at", "revision_id",
        )
        missing = [field for field in required if row.get(field) in (None, "")]
        if missing:
            raise ValueError(f"financial fact {index} missing required fields: {missing}")
        _as_date(row["report_period"], "report_period")
        if row.get("announcement_date") is not None:
            _as_date(row["announcement_date"], "announcement_date")
        available_at = _aware(row["available_at"], "available_at")
        if available_at > cutoff:
            continue
        if not isinstance(row["source"], str) or not row["source"].strip():
            raise ValueError(f"financial fact {index} source must be non-empty")
        if row["statement_type"] not in {"income", "balance", "cashflow"}:
            raise ValueError(f"financial fact {index} has invalid statement_type")
        if not isinstance(row["metric_code"], str) or not row["metric_code"].strip():
            raise ValueError(f"financial fact {index} metric_code must be non-empty")
        _decimal(row.get("metric_value"))
        grouped[_logical_key(row)][row["source"]].append(row)

    selected_rows: list[dict[str, Any]] = []
    for key, source_rows in sorted(grouped.items(), key=lambda item: tuple(str(x) for x in item[0])):
        latest_by_source = []
        for source, observations in source_rows.items():
            latest_time = max(_aware(row["available_at"], "available_at") for row in observations)
            latest = [
                row for row in observations
                if _aware(row["available_at"], "available_at") == latest_time
            ]
            signatures = {_semantic_signature(row) for row in latest}
            if len(signatures) != 1:
                raise ValueError(
                    f"ambiguous same-source financial revisions for {key} at {latest_time.isoformat()}"
                )
            # Identical semantic observations at the same instant are ordered by
            # stable provenance, never by input order.
            chosen = min(
                latest,
                key=lambda row: (
                    str(row.get("revision_id") or ""),
                    str(row.get("source_record_id") or ""),
                ),
            )
            latest_by_source.append(chosen)

        priority_index = {source: index for index, source in enumerate(priorities)}
        latest_by_source.sort(
            key=lambda row: (
                priority_index.get(row["source"], len(priority_index)),
                row["source"],
                str(row.get("revision_id") or ""),
            )
        )
        value_rows = [row for row in latest_by_source if row.get("metric_value") is not None]
        chosen = value_rows[0] if value_rows else latest_by_source[0]
        conflicts: list[dict[str, Any]] = []
        baseline_unit = chosen.get("unit")
        baseline_currency = chosen.get("currency")
        baseline_value = _decimal(chosen.get("metric_value"))
        for row in latest_by_source:
            if row is chosen:
                continue
            differences = []
            if row.get("unit") != baseline_unit:
                differences.append("unit_mismatch")
            if row.get("currency") != baseline_currency:
                differences.append("currency_mismatch")
            candidate_value = _decimal(row.get("metric_value"))
            if (
                baseline_value is not None and candidate_value is not None
                and candidate_value != baseline_value
                and not differences
            ):
                differences.append("value_mismatch")
            if differences:
                conflicts.append({
                    "source": row["source"],
                    "source_record_id": row.get("source_record_id"),
                    "revision_id": row["revision_id"],
                    "differences": differences,
                    "metric_value": str(candidate_value) if candidate_value is not None else None,
                    "unit": row.get("unit"),
                    "currency": row.get("currency"),
                })

        source_ids = sorted({row["source"] for row in latest_by_source})
        chosen_source = chosen["source"]
        if conflicts:
            status = "conflict"
        elif chosen.get("metric_value") is None and len(value_rows) > 0:
            status = "supplemented"
        elif chosen_source != latest_by_source[0]["source"] and len(value_rows) > 0:
            status = "supplemented"
        elif len(latest_by_source) > 1 and len(value_rows) == len(latest_by_source):
            status = "cross_checked"
        elif len(latest_by_source) > 1:
            status = "preferred"
        else:
            status = "single_source"

        selected_rows.append({
            **dict(chosen),
            "metric_value": _decimal(chosen.get("metric_value")),
            "source": chosen_source,
            "source_ids": source_ids,
            "source_record_ids": sorted({
                str(row["source_record_id"]) for row in latest_by_source
                if row.get("source_record_id")
            }),
            "source_observation_count": len(latest_by_source),
            "reconciliation_status": status,
            "conflicts": conflicts,
            "selection_policy": "latest_per_source_then_tqcenter_akshare_baostock_priority",
            "as_of": cutoff,
        })
    return selected_rows


def audit_financial_facts(
    records: Iterable[Mapping[str, Any]],
    *,
    expected_security_codes: Iterable[str] = (),
    as_of: datetime | None = None,
    source_priority: Sequence[str] = DEFAULT_SOURCE_PRIORITY,
) -> dict[str, Any]:
    """Audit PIT financial facts without claiming universe/period completeness."""
    rows = list(records)
    expected = sorted(set(expected_security_codes))
    issues: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    observed_codes: set[str] = set()
    source_counts: dict[str, int] = defaultdict(int)
    pit_violations = 0
    future_row_count = 0
    cutoff = _aware(as_of, "as_of") if as_of is not None else None

    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise TypeError(f"financial fact {index} must be a mapping")
        required = (
            "security_code", "report_period", "statement_type", "metric_code",
            "source", "available_at", "revision_id",
        )
        missing = [field for field in required if row.get(field) in (None, "")]
        if missing:
            issues.append({
                "severity": "error", "code": "missing_required_fields",
                "row_index": index, "fields": missing,
            })
            continue
        report_period = _as_date(row["report_period"], "report_period")
        announcement = row.get("announcement_date")
        if announcement is not None:
            announcement = _as_date(announcement, "announcement_date")
        available = _aware(row["available_at"], "available_at")
        if announcement is None:
            issues.append({
                "severity": "warning", "code": "missing_announcement_date",
                "row_index": index, "security_code": row["security_code"],
            })
        elif available.astimezone(ZoneInfo("Asia/Shanghai")).date() < announcement:
            pit_violations += 1
            issues.append({
                "severity": "error", "code": "available_before_announcement",
                "row_index": index, "security_code": row["security_code"],
            })
        _decimal(row.get("metric_value"))
        identity = (
            row["security_code"], report_period, row["statement_type"],
            row["metric_code"], row["source"], row["revision_id"],
            row.get("consolidation_scope"),
        )
        if identity in seen:
            issues.append({
                "severity": "error", "code": "duplicate_fact_revision",
                "row_index": index, "security_code": row["security_code"],
                "source": row["source"], "revision_id": row["revision_id"],
            })
        seen.add(identity)
        source_counts[row["source"]] += 1
        if cutoff is not None and available > cutoff:
            future_row_count += 1
            continue
        observed_codes.add(row["security_code"])

    unobserved = sorted(set(expected) - observed_codes)
    for code in unobserved:
        issues.append({
            "severity": "warning", "code": "no_financial_rows_for_expected_security",
            "security_code": code,
            "meaning": "no rows observed in this input; financial coverage is unknown",
        })

    selected = reconcile_financial_facts_as_of(
        rows, as_of or datetime.max.replace(tzinfo=timezone.utc),
        source_priority=source_priority,
    )
    conflict_count = sum(row["reconciliation_status"] == "conflict" for row in selected)
    for row in selected:
        if row["conflicts"]:
            issues.append({
                "severity": "warning", "code": "cross_source_conflict",
                "security_code": row["security_code"], "report_period": row["report_period"],
                "statement_type": row["statement_type"], "metric_code": row["metric_code"],
                "conflicts": row["conflicts"],
            })
    errors = sum(item["severity"] == "error" for item in issues)
    warnings = sum(item["severity"] == "warning" for item in issues)
    return {
        "status": "review_required" if errors or warnings else "structurally_consistent",
        "coverage_complete": False,
        "coverage_note": "input row presence is not proof of complete security/period/metric coverage",
        "as_of": cutoff,
        "row_count": len(rows),
        "security_count": len(observed_codes),
        "expected_security_count": len(expected),
        "unobserved_expected_security_count": len(unobserved),
        "unobserved_expected_security_codes": unobserved,
        "source_row_counts": dict(sorted(source_counts.items())),
        "future_row_count_excluded_at_cutoff": future_row_count,
        "selected_fact_count": len(selected),
        "cross_source_conflict_count": conflict_count,
        "pit_violation_count": pit_violations,
        "error_count": errors,
        "warning_count": warnings,
        "issues": issues,
        "selected_facts": selected,
    }
