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


def _count(domain: str, label: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{domain} report {label} count must be a non-negative integer")
    return value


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
    mismatch_rows = _count(domain, "mismatch", counts.get("mismatch", 0))
    comparison_gap_rows = _count(domain, "coverage_gap", counts.get("coverage_gap", 0))
    conflict_rows = _count(domain, "preferred_conflict_rows", payload.get("preferred_conflict_rows", 0))
    row_count = payload.get("row_count")
    if row_count is not None:
        row_count = _count(domain, "row_count", row_count)

    # Stock/index reconciliation reports carry row-level comparison evidence.
    # Recompute their status counts so a stale or hand-edited summary cannot
    # hide mismatches or provider gaps from the acceptance gate.
    if domain in {"stock", "index"}:
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise ValueError(f"{domain} reconciliation report must contain row-level rows")
        if row_count is not None and row_count != len(rows):
            raise ValueError(f"{domain} report row_count does not match rows length")
        row_status_counts = {"mismatch": 0, "coverage_gap": 0}
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError(f"{domain} report row {index} must be an object")
            row_status = row.get("comparison_status")
            if row_status not in {"matched", "mismatch", "coverage_gap", "single_source"}:
                raise ValueError(f"{domain} report row {index} has invalid comparison_status")
            if row_status in row_status_counts:
                row_status_counts[row_status] += 1
        if row_status_counts["mismatch"] != mismatch_rows:
            raise ValueError(f"{domain} report mismatch count does not match row-level evidence")
        if row_status_counts["coverage_gap"] != comparison_gap_rows:
            raise ValueError(f"{domain} report coverage_gap count does not match row-level evidence")

    input_sources = payload.get("input_sources", [])
    if not isinstance(input_sources, list) or any(not isinstance(item, str) or not item for item in input_sources):
        raise ValueError(f"{domain} report input_sources must be a list of non-empty strings")

    source_coverage = coverage.get("sources")
    if not isinstance(source_coverage, dict) or not source_coverage:
        raise ValueError(f"{domain} report coverage audit must contain per-source coverage")
    source_missing_rows = 0
    source_out_of_scope_rows = 0
    for source_id, source_report in source_coverage.items():
        if not isinstance(source_id, str) or not source_id or not isinstance(source_report, dict):
            raise ValueError(f"{domain} report has an invalid per-source coverage entry")
        expected = _count(domain, f"{source_id}.expected_rows", source_report.get("expected_rows"))
        observed = _count(domain, f"{source_id}.observed_rows", source_report.get("observed_rows"))
        missing = _count(domain, f"{source_id}.missing_rows", source_report.get("missing_rows"))
        out_of_scope = _count(domain, f"{source_id}.out_of_scope_rows", source_report.get("out_of_scope_rows"))
        if observed + missing != expected:
            raise ValueError(
                f"{domain} report {source_id} coverage counts are inconsistent: "
                "observed_rows + missing_rows must equal expected_rows"
            )
        source_missing_rows += missing
        source_out_of_scope_rows += out_of_scope

    calendar_complete = coverage.get("calendar_baseline_complete")
    if not isinstance(calendar_complete, bool):
        raise ValueError(f"{domain} report must declare boolean calendar_baseline_complete")
    suspension_complete = coverage.get("suspension_events_complete")
    if domain == "stock" and not isinstance(suspension_complete, bool):
        raise ValueError("stock report must declare boolean suspension_events_complete")

    # Treat contradictions between summary status and evidence as unverified or
    # incomplete. A top-level 'complete' must never override missing source rows.
    effective_status = status
    if source_missing_rows or source_out_of_scope_rows or comparison_gap_rows:
        effective_status = "coverage_gap"
    elif not calendar_complete:
        effective_status = "calendar_baseline_unverified"
    elif domain == "stock" and not suspension_complete:
        effective_status = "suspension_baseline_unverified"

    return {
        "status": effective_status,
        "reported_status": status,
        "mismatch_rows": mismatch_rows,
        "comparison_coverage_gap_rows": comparison_gap_rows,
        "source_missing_rows": source_missing_rows,
        "source_out_of_scope_rows": source_out_of_scope_rows,
        "preferred_conflict_rows": conflict_rows,
        "row_count": row_count,
        "input_sources": input_sources,
        "coverage_summary": {
            key: coverage.get(key) for key in (
                "expected_security_date_pairs", "expected_index_date_pairs",
                "expected_industry_date_pairs", "expected_trade_date_count",
                "missing_rows", "out_of_scope_rows", "calendar_baseline_complete",
                "suspension_events_complete",
            ) if key in coverage
        },
        "source_coverage": source_coverage,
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
        or item["source_missing_rows"] or item["source_out_of_scope_rows"]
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
