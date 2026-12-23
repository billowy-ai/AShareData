"""Create a reviewable daily-bar backfill plan from exact coverage evidence.

This command never calls a provider. It requires a verified trading calendar,
exact missing dates, and (for stocks) a verified suspension-event baseline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from typing import Any

SOURCE_PRIORITY = ("tqcenter", "akshare", "baostock")
_COVERAGE_FIELDS = {
    "stock": ("security_coverage", "security_code"),
    "index": ("index_coverage", "index_code"),
    "industry": ("industry_coverage", "industry_code"),
}


def _date(value: Any, *, label: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO YYYY-MM-DD string") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{label} must use canonical YYYY-MM-DD format")
    return parsed


def _ranges(days: list[date]) -> list[dict[str, str]]:
    """Compress only adjacent calendar dates; exact dates remain authoritative."""
    if not days:
        return []
    result = []
    start = previous = days[0]
    for current in days[1:]:
        if current == previous + timedelta(days=1):
            previous = current
            continue
        result.append({"start_date": start.isoformat(), "end_date": previous.isoformat()})
        start = previous = current
    result.append({"start_date": start.isoformat(), "end_date": previous.isoformat()})
    return result


def _entity(domain: str, item: dict[str, Any]) -> tuple[str, ...]:
    if domain == "industry":
        identity = (
            item.get("classification_system"),
            item.get("classification_version"),
            item.get("industry_code"),
        )
        if not all(isinstance(value, str) and value for value in identity):
            raise ValueError("industry coverage row has invalid classification identity")
        return identity
    key = _COVERAGE_FIELDS[domain][1]
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{domain} coverage row has invalid {key}")
    return (value,)


def build_daily_bar_backfill_plan(
    report_path: Path,
    *,
    domain: str = "stock",
    source_priority: tuple[str, ...] = SOURCE_PRIORITY,
) -> dict[str, Any]:
    if domain not in _COVERAGE_FIELDS:
        raise ValueError("domain must be stock, index or industry")
    raw = report_path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{domain} coverage report must be a JSON object")
    if payload.get("calendar_baseline_complete") is not True:
        raise ValueError("cannot plan backfill: calendar baseline is not verified")
    suspension_complete = payload.get("suspension_events_complete")
    if domain == "stock" and suspension_complete is not True:
        raise ValueError("cannot plan stock backfill: suspension baseline is not verified")
    if (
        not source_priority or len(set(source_priority)) != len(source_priority)
        or any(source not in SOURCE_PRIORITY for source in source_priority)
    ):
        raise ValueError("source_priority must be a unique ordered subset of supported sources")
    sources = payload.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise ValueError(f"{domain} coverage report must contain source coverage")

    # Repair the TQCenter primary dataset. If the input is a DERIVED preferred
    # audit, use its gaps but retain TQCenter as the first acquisition source.
    target_source = "tqcenter" if "tqcenter" in sources else "preferred"
    if target_source not in sources:
        raise ValueError("coverage report must include tqcenter or preferred source evidence")
    coverage_field, _identity_field = _COVERAGE_FIELDS[domain]
    gaps: dict[tuple[str, ...], set[date]] = {}
    evidence_sources: dict[tuple[str, ...], set[str]] = {}

    for source_id, source_report in sources.items():
        if source_id not in {*SOURCE_PRIORITY, "preferred"} or not isinstance(source_report, dict):
            raise ValueError(f"unsupported or malformed source coverage: {source_id!r}")
        expected = source_report.get("expected_rows")
        observed = source_report.get("observed_rows")
        missing = source_report.get("missing_rows")
        out_of_scope = source_report.get("out_of_scope_rows")
        for label, value in (("expected_rows", expected), ("observed_rows", observed),
                             ("missing_rows", missing), ("out_of_scope_rows", out_of_scope)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{source_id}.{label} must be a non-negative integer")
        if observed + missing != expected:
            raise ValueError(f"{source_id} coverage counts are inconsistent")
        if out_of_scope:
            raise ValueError(f"{source_id} contains out-of-scope rows; resolve them before backfill")
        entity_rows = source_report.get(coverage_field)
        if not isinstance(entity_rows, list):
            raise ValueError(f"{source_id} report lacks {coverage_field} evidence")

        totals = {"expected": 0, "observed": 0, "missing": 0, "out_of_scope": 0}
        for item in entity_rows:
            if not isinstance(item, dict):
                raise ValueError(f"{source_id} {coverage_field} row must be an object")
            identity = _entity(domain, item)
            counts = {
                "expected": item.get("expected_rows"),
                "observed": item.get("observed_rows"),
                "missing": item.get("missing_rows"),
                "out_of_scope": item.get("out_of_scope_rows", 0),
            }
            for label, value in counts.items():
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"{source_id} {identity} {label} rows must be non-negative integers")
                totals[label] += value
            if counts["observed"] + counts["missing"] != counts["expected"]:
                raise ValueError(f"{source_id} {identity} coverage counts are inconsistent")
            if counts["out_of_scope"]:
                raise ValueError(f"{source_id} {identity} contains out-of-scope rows")
            if source_id != target_source:
                continue
            exact = item.get("missing_trade_dates")
            if not isinstance(exact, list):
                raise ValueError(
                    f"{source_id} {identity} lacks exact missing dates (missing_trade_dates); "
                    "rerun coverage audit with detailed missing-date evidence"
                )
            parsed = [_date(value, label=f"{source_id} {identity} missing_trade_dates") for value in exact]
            if parsed != sorted(set(parsed)) or len(parsed) != counts["missing"]:
                raise ValueError(f"{source_id} {identity} exact missing dates do not match missing_rows")
            if parsed:
                gaps.setdefault(identity, set()).update(parsed)
                evidence_sources.setdefault(identity, set()).add(source_id)

        if (
            totals["expected"] != expected or totals["observed"] != observed
            or totals["missing"] != missing or totals["out_of_scope"] != out_of_scope
        ):
            raise ValueError(f"{source_id} per-entity coverage counts do not match source summary")

    tasks = []
    for identity in sorted(gaps):
        missing_days = sorted(gaps[identity])
        candidates = [source for source in source_priority if source in sources]
        task: dict[str, Any] = {
            "entity_type": domain,
            "preferred_source": source_priority[0],
            "fallback_sources": [source for source in candidates if source != source_priority[0]],
            "source_evidence": sorted(evidence_sources[identity]),
            "missing_dates": [day.isoformat() for day in missing_days],
            "date_ranges": _ranges(missing_days),
            "missing_date_count": len(missing_days),
            "reason": "expected trading dates have no primary-source observation",
        }
        if domain == "stock":
            task["security_code"] = identity[0]
        elif domain == "index":
            task["index_code"] = identity[0]
        else:
            task.update({
                "classification_system": identity[0],
                "classification_version": identity[1],
                "industry_code": identity[2],
            })
        tasks.append(task)

    return {
        "plan_version": "1.1.0",
        "domain": domain,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "review_required" if tasks else "no_backfill_required",
        "source_priority": list(source_priority),
        "input_report": str(report_path.resolve()),
        "input_report_sha256": hashlib.sha256(raw).hexdigest(),
        "calendar_baseline_complete": True,
        "suspension_events_complete": suspension_complete if domain == "stock" else None,
        "absence_means_suspended": False,
        "task_count": len(tasks),
        "missing_date_count": sum(item["missing_date_count"] for item in tasks),
        "tasks": tasks,
        "execution": {
            "performed": False,
            "requires_human_review": True,
            "note": "This file is a plan only; it does not invoke TQCenter, AKShare or BaoStock.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-report", "--report", dest="report", type=Path, required=True)
    parser.add_argument("--domain", choices=tuple(_COVERAGE_FIELDS), default="stock")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = build_daily_bar_backfill_plan(args.report, domain=args.domain)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
