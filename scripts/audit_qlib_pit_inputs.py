#!/usr/bin/env python3
"""Audit point-in-time readiness of financial and shareholder research inputs.

This is a row-level eligibility audit, not a claim that provider history or
security coverage is complete. Missing availability evidence remains excluded.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ashare_data.metadata import MetadataCatalog
try:
    from scripts.export_qlib_csv import _read_manifest_rows
except ModuleNotFoundError:  # direct `python scripts/...` execution
    from export_qlib_csv import _read_manifest_rows

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _aware(value):
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value


def _audit_timestamp_row(row, *, dataset, require_pit_flag=False,
                         require_announcement_date=True):
    announcement = _date(row.get("announcement_date"))
    available = _aware(row.get("available_at"))
    collected = _aware(row.get("collected_at"))
    reasons = []
    if require_announcement_date and announcement is None:
        reasons.append("missing_announcement_date")
    if available is None:
        reasons.append("missing_or_invalid_available_at")
    if available is not None and announcement is not None:
        if announcement is not None and available.astimezone(SHANGHAI).date() < announcement:
            reasons.append("available_before_announcement")
    if available is not None and collected is not None and available > collected:
        reasons.append("available_after_collection")
    declared = row.get("pit_usable") if require_pit_flag else None
    if require_pit_flag and declared is not True:
        reasons.append("source_not_declared_pit_usable")
    usable = not reasons
    return usable, reasons, {
        "announcement_date": announcement.isoformat() if announcement else None,
        "available_at": available.isoformat() if available else None,
        "collected_at": collected.isoformat() if collected else None,
        "source_pit_usable": declared,
    }


def audit_pit_dataset(rows, *, dataset: str) -> dict:
    if dataset not in {"financial_facts", "shareholder_market_activity", "shareholder_pledge"}:
        raise ValueError(f"unsupported PIT dataset: {dataset}")
    require_flag = dataset == "shareholder_pledge"
    reason_counts = {}
    usable_count = 0
    samples = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{dataset} row {index} must be a mapping")
        if dataset == "financial_facts":
            # Financial facts have a non-null available_at schema contract,
            # but announcement_date is nullable in the schema and must still
            # be present for an actual PIT decision.
            usable, reasons, detail = _audit_timestamp_row(row, dataset=dataset)
        elif dataset == "shareholder_market_activity":
            usable, reasons, detail = _audit_timestamp_row(row, dataset=dataset)
        else:
            # Pledge observation_date is not an announcement timestamp.
            # The source's explicit pit_usable flag is mandatory.
            usable, reasons, detail = _audit_timestamp_row(
                row, dataset=dataset, require_pit_flag=True,
                require_announcement_date=False,
            )
            if row.get("pit_usable") is True and not row.get("source_record_id"):
                reasons.append("missing_source_record_id")
                usable = False
        if usable:
            usable_count += 1
        for reason in reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        if reasons and len(samples) < 20:
            samples.append({
                "row_index": index,
                "security_code": row.get("security_code"),
                "source": row.get("source"),
                "source_record_id": row.get("source_record_id"),
                "reasons": reasons,
                **detail,
            })
    count = len(rows)
    return {
        "dataset": dataset,
        "row_count": count,
        "pit_usable_count": usable_count,
        "excluded_count": count - usable_count,
        "reason_counts": dict(sorted(reason_counts.items())),
        "sample_exclusions": samples,
        "status": "complete" if count and usable_count == count else (
            "coverage_gap" if count else "empty"
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--financial-manifest")
    parser.add_argument("--shareholder-activity-manifest")
    parser.add_argument("--pledge-manifest")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    requested = {
        "financial_facts": args.financial_manifest,
        "shareholder_market_activity": args.shareholder_activity_manifest,
        "shareholder_pledge": args.pledge_manifest,
    }
    requested = {dataset: manifest_id for dataset, manifest_id in requested.items() if manifest_id}
    if not requested:
        parser.error("provide at least one financial/shareholder manifest ID")

    reports = []
    with MetadataCatalog(args.catalog_path) as catalog:
        for dataset, manifest_id in requested.items():
            rows = _read_manifest_rows(catalog, args.data_root, dataset, manifest_id)
            report = audit_pit_dataset(rows, dataset=dataset)
            report["manifest_id"] = manifest_id
            reports.append(report)

    status = "complete" if all(item["status"] == "complete" for item in reports) else "coverage_gap"
    result = {
        "report_version": "1.0.0",
        "status": status,
        "coverage_claim": False,
        "availability_policy": (
            "PIT eligibility requires an explicit announcement_date and timezone-aware "
            "available_at. The timestamp's source semantics/precision must be reviewed "
            "separately; this audit does not upgrade date-only end-of-day estimates into "
            "exact publication timestamps."
        ),
        "datasets": reports,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if status != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
