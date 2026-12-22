"""Audit normalized index daily Parquet files and optionally publish lineage."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.index_data_reconciliation import audit_index_daily_coverage, reconcile_index_daily_sources


def _parse_input(value: str):
    if "=" not in value:
        raise ValueError("each --input must use source_id=parquet_path")
    source, raw_path = value.split("=", 1)
    if source not in {"baostock", "akshare", "tqcenter", "preferred"} or not raw_path:
        raise ValueError("input source must be baostock, akshare, tqcenter, or preferred with a path")
    return source, Path(raw_path)


def _publish(*, output, data_root, manifest_root, catalog_path, parents, run_id, code_version):
    from ashare_data.metadata import (
        MetadataCatalog, build_manifest, file_record, write_manifest,
    )
    from ashare_data.metadata.source_registry import load_source_registry
    from ashare_data.schema import load_registry

    root, target = data_root.resolve(), output.resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("DERIVED report output must be located inside data_root") from exc
    report = json.loads(target.read_text(encoding="utf-8"))
    counts = report["counts"]
    row_count = report["row_count"]
    coverage = report.get("coverage_audit")
    failed = bool(
        counts.get("mismatch", 0) or counts.get("coverage_gap", 0)
        or (coverage and coverage.get("status") != "complete")
        or report.get("preferred_conflict_rows", 0)
    )
    registry_path = Path(__file__).resolve().parents[1] / "configs/schemas/registry.yaml"
    schema_version = load_registry(registry_path)["schema_registry_version"]
    manifest = build_manifest(
        dataset_name="index_daily_reconciliation", dataset_version="1.0.0",
        layer="DERIVED", source_id=None, collected_at=datetime.now(timezone.utc),
        run_id=run_id, schema_registry_version=schema_version, code_version=code_version,
        files=[file_record(target, root=root, row_count=row_count)], row_count=row_count,
        parent_manifest_ids=parents,
        parameters={"report_type":"cross_source_index_daily_reconciliation", "counts":counts,
                    "coverage_audit_status": coverage.get("status") if coverage else None},
        quality_status="failed" if failed else "passed",
    )
    manifest_path = write_manifest(manifest, manifest_root)
    with MetadataCatalog(catalog_path) as catalog:
        source_path = Path(__file__).resolve().parents[1] / "configs/sources/registry.yaml"
        catalog.register_source_registry(load_source_registry(source_path))
        catalog.register_manifest(manifest, manifest_path=manifest_path)
        registered_parents = set(catalog.lineage(manifest.manifest_id))
        if not set(parents).issubset(registered_parents):
            raise RuntimeError("failed to register all reconciliation lineage parents")
    return manifest.manifest_id


def main():
    parser = argparse.ArgumentParser(description="Compare normalized index_daily Parquet files.")
    parser.add_argument("--input", action="append", required=True, metavar="SOURCE=PARQUET")
    parser.add_argument("--output", required=True)
    parser.add_argument("--data-root")
    parser.add_argument("--manifest-root")
    parser.add_argument("--catalog-path")
    parser.add_argument("--parent-manifest", action="append", default=[])
    parser.add_argument("--calendar-parquet")
    parser.add_argument("--index-ranges-json")
    parser.add_argument("--calendar-coverage-json")
    parser.add_argument("--run-id", default="index-daily-reconciliation")
    parser.add_argument("--code-version", default="working-tree")
    args = parser.parse_args()

    inputs = [_parse_input(item) for item in args.input]
    if len({source for source, _ in inputs}) != len(inputs):
        raise SystemExit("each source may be supplied only once")
    source_rows = {}
    for source, path in inputs:
        if not path.is_file():
            raise SystemExit(f"input Parquet does not exist: {path}")
        source_rows[source] = pq.read_table(path).to_pylist()
    comparison_rows = {key:value for key,value in source_rows.items() if key != "preferred"}
    report = reconcile_index_daily_sources(comparison_rows) if comparison_rows else []
    coverage_audit = None
    preferred_conflicts = 0
    if "preferred" in source_rows:
        preferred_conflicts = sum(
            row.get("reconciliation_status") == "conflict"
            or row.get("conflicts_json") not in (None, "", "[]")
            for row in source_rows["preferred"]
        )
    if bool(args.calendar_parquet) != bool(args.index_ranges_json):
        raise SystemExit("--calendar-parquet and --index-ranges-json must be supplied together")
    if args.calendar_coverage_json and not args.calendar_parquet:
        raise SystemExit("--calendar-coverage-json requires --calendar-parquet and --index-ranges-json")
    if args.calendar_parquet:
        calendar_path = Path(args.calendar_parquet)
        ranges_path = Path(args.index_ranges_json)
        if not calendar_path.is_file() or not ranges_path.is_file():
            raise SystemExit("calendar Parquet and index-ranges JSON must exist")
        calendar_rows = pq.read_table(calendar_path).to_pylist()
        with ranges_path.open("r",encoding="utf-8") as stream:
            range_payload = json.load(stream)
        ranges = {
            item["index_code"]: (
                date.fromisoformat(item["valid_from"]),
                date.fromisoformat(item["valid_to"]) if item.get("valid_to") else None,
            )
            for item in range_payload.get("indexes", [])
        }
        expected_dates = [
            row["trade_date"] for row in calendar_rows
            if row.get("market") == "CN" and row.get("is_open") is True
        ]
        baseline_complete = False
        if args.calendar_coverage_json:
            evidence_path = Path(args.calendar_coverage_json)
            if not evidence_path.is_file():
                raise SystemExit(f"calendar coverage evidence does not exist: {evidence_path}")
            with evidence_path.open("r",encoding="utf-8") as stream:
                evidence = json.load(stream)
            if "coverage_report" in evidence:
                evidence = evidence["coverage_report"]
            baseline_complete = (
                evidence.get("market") == "CN"
                and evidence.get("baseline_unobserved_dates") == 0
                and evidence.get("unknown_dates") == 0
            )
        coverage_rows = (
            {"preferred":source_rows["preferred"]}
            if "preferred" in source_rows else comparison_rows
        )
        coverage_audit = audit_index_daily_coverage(
            coverage_rows, expected_trade_dates=expected_dates,
            index_ranges=ranges, calendar_baseline_complete=baseline_complete,
        )
    statuses = ("matched", "mismatch", "coverage_gap", "single_source")
    counts = {status: sum(row["comparison_status"] == status for row in report) for status in statuses}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        "input_sources":[source for source, _ in inputs],
        "row_count":len(report), "counts":counts, "rows":report,
        "coverage_audit":coverage_audit,
        "preferred_conflict_rows":preferred_conflicts,
    }, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

    manifest_id = None
    publication = (args.data_root, args.manifest_root, args.catalog_path)
    if any(publication):
        if not all(publication):
            raise SystemExit("--data-root, --manifest-root and --catalog-path must be supplied together")
        if not args.parent_manifest:
            raise SystemExit("DERIVED publication requires at least one --parent-manifest")
        manifest_id = _publish(
            output=output, data_root=Path(args.data_root),
            manifest_root=Path(args.manifest_root), catalog_path=Path(args.catalog_path),
            parents=args.parent_manifest, run_id=args.run_id, code_version=args.code_version,
        )
    print(json.dumps({
        "input_sources":[source for source, _ in inputs],
        "row_count":len(report), "counts":counts,
        "output":str(output.resolve()), "derived_manifest_id":manifest_id,
        "coverage_audit":coverage_audit,
        "preferred_conflict_rows":preferred_conflicts,
    }, ensure_ascii=False, indent=2))
    if counts["mismatch"] or counts["coverage_gap"] or (
        coverage_audit and coverage_audit["status"] != "complete"
    ) or preferred_conflicts:
        raise SystemExit("index daily reconciliation/coverage audit found conflicts, gaps, or unverified calendar baseline")


if __name__ == "__main__":
    main()
