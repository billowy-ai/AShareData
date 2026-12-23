"""Combine stock, index and industry daily-bar coverage reports into one gate."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ALLOWED_STATUSES = {
    "complete", "coverage_gap", "calendar_baseline_unverified",
    "suspension_baseline_unverified",
}


def _load_domain(path: Path, domain: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"{domain} report does not exist: {path}")
    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{domain} report must be a JSON object")
    coverage = payload.get("coverage_audit")
    if domain == "industry" and coverage is None:
        coverage = payload
    if not isinstance(coverage, dict):
        raise ValueError(f"{domain} report has no coverage audit")
    status = coverage.get("status")
    if status not in _ALLOWED_STATUSES:
        raise ValueError(f"{domain} report has unsupported coverage status: {status!r}")
    counts = payload.get("counts") or {}
    if not isinstance(counts, dict):
        raise ValueError(f"{domain} report counts must be an object")
    mismatch_rows = counts.get("mismatch", 0)
    gap_rows = counts.get("coverage_gap", 0)
    conflict_rows = payload.get("preferred_conflict_rows", 0)
    for label, value in (
        ("mismatch", mismatch_rows), ("coverage_gap", gap_rows),
        ("preferred_conflict_rows", conflict_rows),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{domain} report {label} count must be a non-negative integer")
    return {
        "status": status,
        "mismatch_rows": mismatch_rows,
        "comparison_coverage_gap_rows": gap_rows,
        "preferred_conflict_rows": conflict_rows,
        "row_count": payload.get("row_count"),
        "input_sources": payload.get("input_sources", []),
        "coverage_summary": {
            key: coverage.get(key) for key in (
                "expected_security_date_pairs", "expected_index_date_pairs",
                "expected_industry_date_pairs", "expected_trade_date_count",
                "missing_rows", "out_of_scope_rows", "calendar_baseline_complete",
                "suspension_events_complete",
            ) if key in coverage
        },
        "report_path": str(path.resolve()),
        "report_sha256": hashlib.sha256(raw).hexdigest(),
    }


def build_market_daily_acceptance(reports: dict[str, Path]) -> dict[str, Any]:
    if not reports:
        raise ValueError("at least one stock/index/industry report is required")
    unknown = set(reports) - {"stock", "index", "industry"}
    if unknown:
        raise ValueError(f"unsupported report domains: {sorted(unknown)}")
    domains = {name: _load_domain(path, name) for name, path in sorted(reports.items())}
    statuses = {item["status"] for item in domains.values()}
    has_gaps = any(
        item["status"] == "coverage_gap" or item["comparison_coverage_gap_rows"]
        for item in domains.values()
    )
    has_conflicts = any(
        item["mismatch_rows"] or item["preferred_conflict_rows"]
        for item in domains.values()
    )
    if has_gaps:
        overall = "coverage_gap"
    elif has_conflicts:
        overall = "source_conflict"
    elif "calendar_baseline_unverified" in statuses:
        overall = "calendar_baseline_unverified"
    elif "suspension_baseline_unverified" in statuses:
        overall = "suspension_baseline_unverified"
    else:
        overall = "complete"
    return {
        "report_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": overall,
        "included_domains": sorted(domains),
        "domains": domains,
        "acceptance_rule": (
            "complete requires every supplied domain to have complete coverage, "
            "zero cross-source mismatches and zero preferred conflict rows"
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-report", type=Path)
    parser.add_argument("--index-report", type=Path)
    parser.add_argument("--industry-report", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reports = {
        name: path for name, path in (
            ("stock", args.stock_report), ("index", args.index_report),
            ("industry", args.industry_report),
        ) if path is not None
    }
    try:
        result = build_market_daily_acceptance(reports)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] != "complete":
        raise SystemExit(f"market daily acceptance failed: {result['status']}")


if __name__ == "__main__":
    main()
