"""Merge immutable normalized stock_daily batch Parquets into one lineage-tracked dataset.

The merge never overwrites source batches and rejects duplicate security/date keys.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"tqcenter", "akshare", "baostock"}


def merge_daily_bar_batch_rows(paths: list[Path], *, source_id: str) -> list[dict[str, Any]]:
    if source_id not in SOURCES:
        raise ValueError(f"unsupported stock_daily source: {source_id}")
    if not paths:
        raise ValueError("at least one normalized Parquet input is required")
    resolved = [path.resolve() for path in paths]
    if len(resolved) != len(set(resolved)):
        raise ValueError("duplicate Parquet input paths are not allowed")
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, date]] = set()
    for path in resolved:
        if not path.is_file():
            raise FileNotFoundError(f"normalized batch Parquet does not exist: {path}")
        for row in pq.read_table(path).to_pylist():
            if row.get("source") != source_id:
                raise ValueError(f"row source does not match selected source {source_id}: {path}")
            code, day = row.get("security_code"), row.get("trade_date")
            if not isinstance(code, str) or type(day) is not date:
                raise ValueError(f"invalid security/date key in normalized batch: {path}")
            key = (code, day)
            if key in seen:
                raise ValueError(f"duplicate stock_daily key across batches: {code} {day}")
            seen.add(key)
            rows.append(row)
    if not rows:
        raise ValueError("normalized batch inputs contain no rows")
    return sorted(rows, key=lambda row: (row["security_code"], row["trade_date"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=sorted(SOURCES))
    parser.add_argument("--input", action="append", required=True, type=Path, metavar="PARQUET")
    parser.add_argument("--parent-manifest", action="append", required=True, metavar="MANIFEST_ID")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    try:
        rows = merge_daily_bar_batch_rows(args.input, source_id=args.source)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    if len(args.input) != len(args.parent_manifest):
        raise SystemExit("each Parquet input must have exactly one --parent-manifest")
    if len(args.parent_manifest) != len(set(args.parent_manifest)):
        raise SystemExit("duplicate parent manifest IDs are not allowed")

    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
    table, report = build_dataset_table(
        rows, dataset_name="stock_daily", registry_path=registry_path,
        validator=validator, run_id=args.run_id,
        expected_start_date=min(row["trade_date"] for row in rows),
        expected_end_date=max(row["trade_date"] for row in rows),
    )
    with MetadataCatalog(args.catalog_path) as catalog:
        registered = {
            item["manifest_id"]: item for item in catalog.list_manifests("stock_daily")
        }
        for manifest_id in args.parent_manifest:
            parent = registered.get(manifest_id)
            if parent is None:
                raise ValueError(f"parent manifest is not a registered stock_daily dataset: {manifest_id}")
            if parent["source_id"] != args.source or parent["quality_status"] != "passed":
                raise ValueError(f"parent manifest source/quality does not match {args.source}: {manifest_id}")
        manifest, manifest_path = publish_dataset(
            table, dataset_name="stock_daily",
            path=(args.data_root / "normalized" / "market" / "stock_daily" / args.source / f"{args.run_id}.parquet").resolve(),
            data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, source_id=args.source, run_id=args.run_id,
            dataset_version="1.0.0", schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=tuple(args.parent_manifest),
            min_date=min(row["trade_date"] for row in rows),
            max_date=max(row["trade_date"] for row in rows),
            parameters={
                "operation": "merge_normalized_daily_bar_batches",
                "input_batch_count": len(args.input),
                "input_paths": [str(path.resolve()) for path in args.input],
                "input_manifest_ids": args.parent_manifest,
                "duplicate_keys_rejected": True,
            },
        )
    print(json.dumps({
        "status": "completed",
        "source": args.source,
        "row_count": table.num_rows,
        "input_batch_count": len(args.input),
        "manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path),
        "quality_passed": report.passed,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
