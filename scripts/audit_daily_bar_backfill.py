"""Audit whether an approved daily-bar backfill plan closed its exact coverage gaps.

The audit compares an immutable review-only plan with a fresh coverage report.
It never collects data or interprets missing observations as suspensions/holidays.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.plan_daily_bar_backfill import (
        SOURCE_PRIORITY,
        build_daily_bar_backfill_plan,
    )
except ModuleNotFoundError:  # direct execution: python scripts/audit_daily_bar_backfill.py
    from plan_daily_bar_backfill import SOURCE_PRIORITY, build_daily_bar_backfill_plan


def _identity(domain: str, task: dict[str, Any]) -> tuple[str, ...]:
    if domain == "stock":
        keys = ("security_code",)
    elif domain == "index":
        keys = ("index_code",)
    else:
        keys = ("classification_system", "classification_version", "industry_code")
    values = tuple(task.get(key) for key in keys)
    if any(not isinstance(value, str) or not value for value in values):
        raise ValueError(f"invalid {domain} task identity")
    return values


def _date_set(values: Any, label: str) -> set[str]:
    if not isinstance(values, list):
        raise ValueError(f"{label} must be a list")
    result: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"{label} must contain ISO date strings")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{label} contains an invalid ISO date: {value!r}") from exc
        if parsed.isoformat() != value or value in result:
            raise ValueError(f"{label} contains non-canonical or duplicate dates")
        result.add(value)
    return result


def _validate_ranges(ranges: Any, days: set[str], label: str) -> None:
    if not isinstance(ranges, list):
        raise ValueError(f"{label} date_ranges must be a list")
    expanded: set[str] = set()
    for item in ranges:
        if not isinstance(item, dict):
            raise ValueError(f"{label} contains an invalid date range")
        start, end = item.get("start_date"), item.get("end_date")
        start_day = date.fromisoformat(start) if isinstance(start, str) else None
        end_day = date.fromisoformat(end) if isinstance(end, str) else None
        if start_day is None or end_day is None or start_day.isoformat() != start or end_day.isoformat() != end:
            raise ValueError(f"{label} contains a non-canonical date range")
        if end_day < start_day:
            raise ValueError(f"{label} contains a reversed date range")
        current = start_day
        while current <= end_day:
            value = current.isoformat()
            if value in expanded:
                raise ValueError(f"{label} date_ranges overlap")
            expanded.add(value)
            current += timedelta(days=1)
    if expanded != days:
        raise ValueError(f"{label} date_ranges do not match exact missing_dates")


def _validate_plan(plan: Any) -> tuple[str, dict[tuple[str, ...], set[str]]]:
    if not isinstance(plan, dict) or plan.get("plan_version") != "1.1.0":
        raise ValueError("unsupported or malformed backfill plan")
    domain = plan.get("domain")
    if domain not in {"stock", "index", "industry"}:
        raise ValueError("backfill plan has an unsupported domain")
    execution = plan.get("execution")
    if not isinstance(execution, dict) or execution.get("performed") is not False:
        raise ValueError("backfill plan must be a review-only, non-executed plan")
    if plan.get("calendar_baseline_complete") is not True:
        raise ValueError("backfill plan lacks verified calendar baseline")
    if domain == "stock" and plan.get("suspension_events_complete") is not True:
        raise ValueError("backfill plan lacks verified suspension baseline")
    priority = plan.get("source_priority")
    if (
        not isinstance(priority, list) or not priority
        or any(not isinstance(item, str) for item in priority)
        or priority[0] != "tqcenter" or len(priority) != len(set(priority))
        or any(item not in SOURCE_PRIORITY for item in priority)
    ):
        raise ValueError("backfill plan has invalid TQCenter-first source priority")
    digest = plan.get("input_report_sha256")
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError("backfill plan has an invalid input report SHA-256")
    tasks = plan.get("tasks")
    task_count = plan.get("task_count")
    if (
        not isinstance(tasks, list) or isinstance(task_count, bool)
        or not isinstance(task_count, int) or task_count != len(tasks)
    ):
        raise ValueError("backfill plan task_count does not match tasks")
    if plan.get("status") not in {"review_required", "no_backfill_required"}:
        raise ValueError("backfill plan has an invalid status")
    if (bool(tasks) != (plan["status"] == "review_required")):
        raise ValueError("backfill plan status contradicts its tasks")

    original: dict[tuple[str, ...], set[str]] = {}
    total = 0
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("backfill task must be an object")
        key = _identity(domain, task)
        if key in original:
            raise ValueError(f"duplicate backfill task identity: {key}")
        if task.get("preferred_source") != priority[0]:
            raise ValueError(f"backfill task {key} violates preferred source priority")
        dates = _date_set(task.get("missing_dates"), f"task {key} missing_dates")
        if not dates:
            raise ValueError(f"backfill task {key} has no missing dates")
        if task.get("missing_date_count") != len(dates):
            raise ValueError(f"backfill task {key} missing_date_count is inconsistent")
        _validate_ranges(task.get("date_ranges"), dates, f"task {key}")
        original[key] = dates
        total += len(dates)
    missing_count = plan.get("missing_date_count")
    if isinstance(missing_count, bool) or not isinstance(missing_count, int) or missing_count != total:
        raise ValueError("backfill plan missing_date_count does not match task evidence")
    return domain, original


def audit_daily_bar_backfill(plan_path: Path, coverage_report_path: Path) -> dict[str, Any]:
    plan_raw = plan_path.read_bytes()
    plan = json.loads(plan_raw.decode("utf-8"))
    domain, original = _validate_plan(plan)

    # Reuse the strict plan builder to validate post-collection calendar and
    # suspension baselines, source totals, per-entity totals and exact dates.
    remaining_plan = build_daily_bar_backfill_plan(coverage_report_path, domain=domain)
    remaining: dict[tuple[str, ...], set[str]] = {}
    for task in remaining_plan["tasks"]:
        key = _identity(domain, task)
        remaining[key] = _date_set(task["missing_dates"], f"remaining task {key} missing_dates")

    rows = []
    resolved_count = 0
    remaining_original_count = 0
    for key in sorted(original):
        still_missing = original[key] & remaining.get(key, set())
        resolved = original[key] - still_missing
        resolved_count += len(resolved)
        remaining_original_count += len(still_missing)
        rows.append({
            "entity": list(key),
            "planned_missing_date_count": len(original[key]),
            "resolved_date_count": len(resolved),
            "remaining_missing_dates": sorted(still_missing),
            "status": "resolved" if not still_missing else (
                "partially_resolved" if resolved else "unresolved"
            ),
        })

    newly_missing = []
    for key, dates in sorted(remaining.items()):
        extra = dates - original.get(key, set())
        if extra:
            newly_missing.append({"entity": list(key), "missing_dates": sorted(extra)})

    coverage_raw = coverage_report_path.read_bytes()
    coverage_payload = json.loads(coverage_raw.decode("utf-8"))
    if not isinstance(coverage_payload, dict):
        raise ValueError("post-collection coverage report must be a JSON object")
    conflicts = coverage_payload.get("preferred_conflict_rows")
    if conflicts is None:
        counts = coverage_payload.get("counts") or {}
        if not isinstance(counts, dict):
            raise ValueError("post-collection coverage report counts must be an object")
        conflicts = counts.get("preferred_conflict_rows", 0)
    if isinstance(conflicts, bool) or not isinstance(conflicts, int) or conflicts < 0:
        raise ValueError("post-collection preferred_conflict_rows must be a non-negative integer")

    if conflicts:
        status = "source_conflict"
    elif remaining_original_count:
        status = "partial"
    elif newly_missing:
        status = "original_gaps_resolved_new_gaps_detected"
    else:
        status = "resolved"

    return {
        "audit_version": "1.1.0",
        "domain": domain,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "plan_sha256": hashlib.sha256(plan_raw).hexdigest(),
        "post_coverage_report_sha256": hashlib.sha256(coverage_raw).hexdigest(),
        "planned_task_count": len(original),
        "planned_missing_date_count": sum(len(value) for value in original.values()),
        "resolved_date_count": resolved_count,
        "remaining_original_missing_date_count": remaining_original_count,
        "new_missing_date_count": sum(len(item["missing_dates"]) for item in newly_missing),
        "new_missing": newly_missing,
        "preferred_conflict_rows": conflicts,
        "entities": rows,
        "execution": {
            "performed": False,
            "note": "Evidence comparison only; no provider is called and no market data is modified.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--coverage-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = audit_daily_bar_backfill(args.plan, args.coverage_report)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
