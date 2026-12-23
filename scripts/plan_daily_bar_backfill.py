"""Create a reviewable stock daily-bar backfill plan from coverage evidence.

This command never calls a provider. It requires complete calendar and
suspension baselines plus exact missing trading dates in the audit report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from typing import Any

SOURCE_PRIORITY = ("tqcenter", "akshare", "baostock")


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


def build_daily_bar_backfill_plan(
    report_path: Path,
    *,
    source_priority: tuple[str, ...] = SOURCE_PRIORITY,
) -> dict[str, Any]:
    raw = report_path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("stock coverage report must be a JSON object")
    if payload.get("calendar_baseline_complete") is not True:
        raise ValueError("cannot plan automatic backfill: calendar baseline is not verified")
    if payload.get("suspension_events_complete") is not True:
        raise ValueError("cannot plan automatic backfill: suspension baseline is not verified")
    sources = payload.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise ValueError("stock coverage report must contain source coverage")
    if (
        not source_priority or len(set(source_priority)) != len(source_priority)
        or any(source not in SOURCE_PRIORITY for source in source_priority)
    ):
        raise ValueError("source_priority must be a unique ordered subset of supported sources")

    # Plan repairs against preferred TQCenter observations. A "preferred"
    # audit can be used when the report comes from the DERIVED dataset.
    target_source = "tqcenter" if "tqcenter" in sources else "preferred"
    if target_source not in sources:
        raise ValueError("coverage report must include tqcenter or preferred source evidence")
    gaps: dict[str, set[date]] = {}
    evidence_sources: dict[str, set[str]] = {}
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
        security_rows = source_report.get("security_coverage")
        if not isinstance(security_rows, list):
            raise ValueError(f"{source_id} report lacks per-security coverage evidence")
        source_gap_total = 0
        source_expected_total = 0
        source_observed_total = 0
        source_out_of_scope_total = 0
        for item in security_rows:
            if not isinstance(item, dict):
                raise ValueError(f"{source_id} security coverage row must be an object")
            code = item.get("security_code")
            if not isinstance(code, str) or not code:
                raise ValueError(f"{source_id} security coverage row has invalid security_code")
            row_expected = item.get("expected_rows")
            row_observed = item.get("observed_rows")
            row_missing = item.get("missing_rows")
            row_out_of_scope = item.get("out_of_scope_rows")
            for label, value in (("expected_rows", row_expected), ("observed_rows", row_observed),
                                 ("missing_rows", row_missing), ("out_of_scope_rows", row_out_of_scope)):
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"{source_id} {code} {label} must be a non-negative integer")
            if row_observed + row_missing != row_expected:
                raise ValueError(f"{source_id} {code} security coverage counts are inconsistent")
            if row_out_of_scope:
                raise ValueError(f"{source_id} {code} contains out-of-scope rows")
            source_expected_total += row_expected
            source_observed_total += row_observed
            source_gap_total += row_missing
            source_out_of_scope_total += row_out_of_scope
            if source_id != target_source:
                continue
            exact = item.get("missing_trade_dates")
            if not isinstance(exact, list):
                raise ValueError(
                    f"{source_id} {code} lacks exact missing_trade_dates; "
                    "rerun coverage audit with detailed missing-date evidence"
                )
            parsed = [_date(value, label=f"{source_id} {code} missing_trade_dates") for value in exact]
            if parsed != sorted(set(parsed)) or len(parsed) != row_missing:
                raise ValueError(f"{source_id} {code} exact missing dates do not match missing_rows")
            if parsed:
                gaps.setdefault(code, set()).update(parsed)
                evidence_sources.setdefault(code, set()).add(source_id)
        if (
            source_gap_total != missing or source_expected_total != expected
            or source_observed_total != observed or source_out_of_scope_total != out_of_scope
        ):
            raise ValueError(f"{source_id} per-security coverage counts do not match source summary")

    tasks = []
    for code in sorted(gaps):
        missing_days = sorted(gaps[code])
        candidates = [source for source in source_priority if source in sources]
        tasks.append({
            "security_code": code,
            "preferred_source": source_priority[0],
            "fallback_sources": [source for source in candidates if source != source_priority[0]],
            "source_evidence": sorted(evidence_sources[code]),
            "missing_dates": [day.isoformat() for day in missing_days],
            "date_ranges": _ranges(missing_days),
            "missing_date_count": len(missing_days),
            "reason": "expected trading dates have no source observation",
        })

    return {
        "plan_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "review_required" if tasks else "no_backfill_required",
        "source_priority": list(source_priority),
        "input_report": str(report_path.resolve()),
        "input_report_sha256": hashlib.sha256(raw).hexdigest(),
        "calendar_baseline_complete": True,
        "suspension_events_complete": True,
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
    parser.add_argument("--stock-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = build_daily_bar_backfill_plan(args.stock_report)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
