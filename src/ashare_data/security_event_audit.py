"""Structural audit and conservative PIT timeline for reviewed security-risk events.

This module audits event evidence; it does not infer missing events or claim
historical coverage from the absence of rows.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any, Iterable, Mapping

_RISK_TYPES = {
    "risk_warning_applied",
    "risk_warning_changed",
    "risk_warning_removed",
}


def _plain_date(value: Any, field: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{field} must be datetime.date or None")
    return value


def audit_security_event_history(
    records: Iterable[Mapping[str, Any]],
    *,
    expected_security_codes: Iterable[str] = (),
) -> dict[str, Any]:
    """Audit normalized event rows and derive known risk-warning intervals.

    The returned intervals are only the state explicitly established by reviewed
    events. They begin at the first known effective transition; no initial state
    is assumed. Conflicting transitions at one effective date are not resolved.
    """
    rows = list(records)
    expected = sorted(set(expected_security_codes))
    issues: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    by_security: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    event_counts: dict[str, int] = defaultdict(int)

    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise TypeError(f"event row {index} must be a mapping")
        code = row.get("security_code")
        event_id = row.get("event_id")
        event_type = row.get("event_type")
        if not isinstance(code, str) or not code.strip():
            raise ValueError(f"event row {index} requires security_code")
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError(f"event row {index} requires event_id")
        if event_id in seen_ids:
            issues.append({
                "severity": "error", "code": "duplicate_event_id",
                "security_code": code, "event_id": event_id, "row_index": index,
            })
        seen_ids.add(event_id)
        if event_type not in {
            "risk_warning_applied", "risk_warning_changed",
            "risk_warning_removed", "trading_suspended", "trading_resumed",
            "delisting_risk", "delisting", "other",
        }:
            raise ValueError(f"event row {index} has unsupported event_type")
        announcement_date = _plain_date(row.get("announcement_date"), "announcement_date")
        effective_date = _plain_date(row.get("effective_date"), "effective_date")
        end_date = _plain_date(row.get("end_date"), "end_date")
        if end_date is not None and effective_date is not None and end_date <= effective_date:
            issues.append({
                "severity": "error", "code": "invalid_effective_interval",
                "security_code": code, "event_id": event_id,
            })
        if event_type in _RISK_TYPES and effective_date is None:
            issues.append({
                "severity": "warning", "code": "risk_event_missing_effective_date",
                "security_code": code, "event_id": event_id,
            })
        if not row.get("source_record_id"):
            issues.append({
                "severity": "warning", "code": "missing_source_record_id",
                "security_code": code, "event_id": event_id,
            })
        if announcement_date is None and row.get("announced_at") is None:
            issues.append({
                "severity": "error", "code": "missing_announcement_time",
                "security_code": code, "event_id": event_id,
            })
        announced_at = row.get("announced_at")
        if announced_at is not None and (
            not isinstance(announced_at, datetime)
            or announced_at.tzinfo is None
            or announced_at.utcoffset() is None
        ):
            raise ValueError(f"event row {index} announced_at must be timezone-aware")
        if (
            announcement_date is not None
            and effective_date is not None
            and announcement_date > effective_date
        ):
            issues.append({
                "severity": "warning", "code": "announcement_after_effective_date",
                "security_code": code, "event_id": event_id,
            })
        by_security[code].append(row)
        event_counts[event_type] += 1

    unobserved = sorted(set(expected) - set(by_security))
    for code in unobserved:
        issues.append({
            "severity": "warning", "code": "no_event_rows_for_expected_security",
            "security_code": code,
            "meaning": "no rows observed; this does not prove no historical events",
        })

    timelines: list[dict[str, Any]] = []
    for code, security_rows in sorted(by_security.items()):
        transitions: dict[date, list[Mapping[str, Any]]] = defaultdict(list)
        for row in security_rows:
            if row.get("event_type") in _RISK_TYPES and row.get("effective_date") is not None:
                transitions[row["effective_date"]].append(row)

        timeline_events: list[tuple[date, str | None, list[str], date | None]] = []
        for effective_date, same_day in sorted(transitions.items()):
            semantics = {
                (row.get("event_type"), row.get("event_subtype"), row.get("end_date"))
                for row in same_day
            }
            event_ids = sorted(str(row["event_id"]) for row in same_day)
            if len(semantics) != 1:
                issues.append({
                    "severity": "error", "code": "ambiguous_risk_transition",
                    "security_code": code, "effective_date": effective_date.isoformat(),
                    "event_ids": event_ids,
                })
                # Keep the ambiguity as a boundary. Never extend the preceding
                # known state across a date whose transition cannot be resolved.
                timeline_events.append((effective_date, None, event_ids, None))
                continue
            event_type, subtype, end_date = next(iter(semantics))
            if end_date is not None and end_date <= effective_date:
                timeline_events.append((effective_date, None, event_ids, None))
                continue
            if event_type == "risk_warning_removed":
                state = "none"
            elif event_type == "risk_warning_applied":
                state = str(subtype or "active")
            else:
                state = str(subtype or "changed")
            timeline_events.append((effective_date, state, event_ids, end_date))

        for index, (valid_from, state, event_ids, explicit_end) in enumerate(timeline_events):
            if state is None:
                continue
            next_transition = (
                timeline_events[index + 1][0]
                if index + 1 < len(timeline_events) else None
            )
            boundaries = [value for value in (explicit_end, next_transition) if value is not None]
            valid_to = min(boundaries) if boundaries else None
            timelines.append({
                "security_code": code,
                "state": state,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "source_event_ids": event_ids,
                "temporal_precision": "effective_interval",
                "initial_state_before_valid_from": "unknown",
                "interval_end_basis": (
                    "explicit_end_date_and_next_transition"
                    if explicit_end is not None and next_transition is not None
                    else "explicit_end_date" if explicit_end is not None
                    else "next_transition" if next_transition is not None
                    else "open_ended_until_new_evidence"
                ),
            })

    error_count = sum(issue["severity"] == "error" for issue in issues)
    warning_count = sum(issue["severity"] == "warning" for issue in issues)
    return {
        "status": "review_required" if issues else "structurally_consistent",
        "coverage_complete": False,
        "coverage_note": "event-row absence is not evidence that no event occurred",
        "row_count": len(rows),
        "security_count": len(by_security),
        "expected_security_count": len(expected),
        "unobserved_expected_security_count": len(unobserved),
        "unobserved_expected_security_codes": unobserved,
        "event_type_counts": dict(sorted(event_counts.items())),
        "risk_warning_interval_count": len(timelines),
        "error_count": error_count,
        "warning_count": warning_count,
        "issues": issues,
        "risk_warning_intervals": timelines,
    }
