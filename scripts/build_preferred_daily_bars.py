#!/usr/bin/env python3
"""Build the TQCenter-first preferred stock_daily DERIVED dataset."""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.market_data_reconciliation import select_preferred_stock_daily
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]
PRIORITY = ("tqcenter", "akshare", "baostock")


def _mapping(value: str, label: str):
    if "=" not in value:
        raise ValueError(f"{label} must use source=value")
    source, item = value.split("=", 1)
    if source not in PRIORITY or not item:
        raise ValueError(f"{label} source must be one of {PRIORITY}")
    return source, item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, metavar="SOURCE=PARQUET")
    parser.add_argument("--parent-manifest", action="append", required=True, metavar="SOURCE=MANIFEST_ID")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    input_paths = dict(_mapping(item, "--input") for item in args.input)
    parent_ids = dict(_mapping(item, "--parent-manifest") for item in args.parent_manifest)
    if len(input_paths) != len(args.input) or len(parent_ids) != len(args.parent_manifest):
        raise SystemExit("duplicate source supplied")
    if set(input_paths) != set(parent_ids):
        raise SystemExit("each input source must have exactly one matching parent manifest")
    source_rows = {}
    for source, raw_path in input_paths.items():
        path = Path(raw_path)
        if not path.is_file():
            raise SystemExit(f"normalized source Parquet does not exist: {path}")
        source_rows[source] = pq.read_table(path).to_pylist()

    rows = select_preferred_stock_daily(source_rows, priority=PRIORITY)
    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
    table, report = build_dataset_table(
        rows, dataset_name="stock_daily_preferred",
        registry_path=registry_path, validator=validator,
        run_id=args.run_id,
    )
    registry = load_registry(registry_path)
    conflict_count = sum(row["reconciliation_status"] == "conflict" for row in rows)
    supplemented_count = sum(row["reconciliation_status"] == "supplemented" for row in rows)
    with MetadataCatalog(args.catalog_path) as catalog:
        registered = {
            item["manifest_id"]: item
            for item in catalog.list_manifests("stock_daily")
        }
        for source, manifest_id in parent_ids.items():
            parent = registered.get(manifest_id)
            if parent is None:
                raise ValueError(f"parent manifest is not a registered stock_daily dataset: {manifest_id}")
            if parent["source_id"] != source or parent["quality_status"] != "passed":
                raise ValueError(f"parent manifest source/quality does not match input {source}: {manifest_id}")
        manifest, manifest_path = publish_dataset(
            table, dataset_name="stock_daily_preferred",
            path=args.data_root / "derived" / "market" / "stock_daily_preferred" / f"{args.run_id}.parquet",
            data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, source_id=None, run_id=args.run_id,
            dataset_version="1.0.0",
            schema_registry_path=registry_path, code_version=args.code_version,
            quality_report=report,
            parent_manifest_ids=tuple(parent_ids[source] for source in PRIORITY if source in parent_ids),
            min_date=min(row["trade_date"] for row in rows),
            max_date=max(row["trade_date"] for row in rows),
            parameters={
                "selection_policy": ">".join(PRIORITY),
                "input_sources": [source for source in PRIORITY if source in source_rows],
                "input_manifest_ids": parent_ids,
                "conflict_rows": conflict_count,
                "supplemented_rows": supplemented_count,
                "conflicts_are_retained": True,
            },
        )
    print(json.dumps({
        "status": "completed",
        "dataset": "stock_daily_preferred",
        "row_count": table.num_rows,
        "conflict_rows": conflict_count,
        "supplemented_rows": supplemented_count,
        "selection_policy": ">".join(PRIORITY),
        "manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path),
        "quality_passed": report.passed,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
