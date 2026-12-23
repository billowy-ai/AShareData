"""Audit whether an approved daily-bar backfill plan closed its exact coverage gaps.

The audit compares the original plan with a fresh coverage report. It does not
collect data or infer that a missing observation is a suspension/holiday.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

try:\n    from scripts.plan_daily_bar_backfill import build_daily_bar_backfill_plan\nexcept ModuleNotFoundError:  # direct execution: python scripts/audit_daily_bar_backfill.py\n    from plan_daily_bar_backfill import build_daily_bar_backfill_plan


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
    result = set()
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


def audit_daily_bar_backfill(plan_path: Path, coverage_report_path: Path) -> dict[str, Any]:
    plan_raw = plan_path.read_bytes()
    plan = json.loads(plan_raw.decode("utf-8"))
    if not isinstance(plan, dict) or plan.get("plan_version") != "1.1.0":
        raise ValueError("unsupported or malformed backfill plan")
    domain = plan.get("domain")
    if domain not in {"stock", "index", "industry"}:
        raise ValueError("backfill plan has an unsupported domain")
    if plan.get("execution", {}).get("performed") is not False:
        raise ValueError("backfill plan must be a review-only, non-executed plan")
    original_tasks = plan.get("tasks")
    if not isinstance(original_tasks, list):
        raise ValueError("backfill plan tasks must be a list")

    original: dict[tuple[str, ...], set[str]] = {}
    for task in original_tasks:
        if not isinstance(task, dict):
            raise ValueError("backfill task must be an object")
        key = _identity(domain, task)
        if key in original:
            raise ValueError(f"duplicate backfill task identity: {key}")
        dates = _date_set(task.get("missing_dates"), f"task {key} missing_dates")
        if not dates:
            raise ValueError(f"backfill task {key} has no missing dates")
        if task.get("missing_date_count") != len(dates):
            raise ValueError(f"backfill task {key} missing_date_count is inconsistent")
        original[key] = dates

    # Reuse the strict plan builder to validate the post-collection report's
    # calendar/suspension baselines, source totals, per-entity totals and exact
    # missing-date evidence. Only the newly observed gaps are used below.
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
    for key, dates in remaining.items():
        extra = dates - original.get(key, set())
        if extra:
            newly_missing.append({"entity": list(key), "missing_dates": sorted(extra)})

    coverage_raw = coverage_report_path.read_bytes()
    coverage_payload = json.loads(coverage_raw.decode("utf-8"))
    coverage_conflicts = coverage_payload.get("preferred_conflict_rows")
    if coverage_conflicts is None:
        coverage_conflicts = (coverage_payload.get("counts") or {}).get("preferred_conflict_rows", 0)
    if isinstance(coverage_conflicts, bool) or not isinstance(coverage_conflicts, int) or coverage_conflicts < 0:
        raise ValueError("post-collection preferred_conflict_rows must be a non-negative integer")

    if remaining_original_count:
        status = "partial"
    elif newly_missing:
        status = "original_gaps_resolved_new_gaps_detected"
    else:
        status = "resolved"

    return {
        "audit_version": "1.0.0",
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
        "preferred_conflict_rows": coverage_conflicts,
        "entities": rows,
        "execution": {
            "performed": False,
            "note": "This is an evidence comparison only; it does not fetch or modify market data.",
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
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
