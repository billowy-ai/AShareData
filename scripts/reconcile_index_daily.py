"""Audit normalized index daily Parquet files and optionally publish lineage."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.index_data_reconciliation import reconcile_index_daily_sources


def _parse_input(value: str):
    if "=" not in value:
        raise ValueError("each --input must use source_id=parquet_path")
    source, raw_path = value.split("=", 1)
    if source not in {"baostock", "akshare", "tqcenter"} or not raw_path:
        raise ValueError("input source must be baostock, akshare, or tqcenter with a path")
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
    failed = bool(counts.get("mismatch", 0) or counts.get("coverage_gap", 0))
    registry_path = Path(__file__).resolve().parents[1] / "configs/schemas/registry.yaml"
    schema_version = load_registry(registry_path)["schema_registry_version"]
    manifest = build_manifest(
        dataset_name="index_daily_reconciliation", dataset_version="1.0.0",
        layer="DERIVED", source_id=None, collected_at=datetime.now(timezone.utc),
        run_id=run_id, schema_registry_version=schema_version, code_version=code_version,
        files=[file_record(target, root=root, row_count=row_count)], row_count=row_count,
        parent_manifest_ids=parents,
        parameters={"report_type":"cross_source_index_daily_reconciliation", "counts":counts},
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
    report = reconcile_index_daily_sources(source_rows)
    statuses = ("matched", "mismatch", "coverage_gap", "single_source")
    counts = {status: sum(row["comparison_status"] == status for row in report) for status in statuses}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        "input_sources":[source for source, _ in inputs],
        "row_count":len(report), "counts":counts, "rows":report,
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
    }, ensure_ascii=False, indent=2))
    if counts["mismatch"] or counts["coverage_gap"]:
        raise SystemExit("index daily reconciliation found conflicts or coverage gaps")


if __name__ == "__main__":
    main()
