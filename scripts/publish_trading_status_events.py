#!/usr/bin/env python3
"""Publish reviewed suspension/resumption evidence into trading_status_events.

The input JSONL is an evidence-normalization handoff, not a provider adapter.
Every row must retain source and source_record_id. One or more registered RAW
manifest files must be supplied as lineage parents.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from ashare_data.metadata import MetadataCatalog, read_manifest
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry
from ashare_data.security_pipeline import (
    build_trading_status_event_table,
    publish_trading_status_event_dataset,
)

ROOT = Path(__file__).resolve().parents[1]


def _read_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-jsonl", type=Path, required=True)
    parser.add_argument("--parent-manifest", type=Path, action="append", required=True,
                        help="Registered RAW manifest JSON; repeat for multiple source batches")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.run_id):
        parser.error("--run-id must be 1..80 safe characters")
    return args


def main():
    args = parse_args()
    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    registry = load_registry(registry_path)
    raw_manifests = [read_manifest(path) for path in args.parent_manifest]
    invalid = [item.manifest_id for item in raw_manifests if item.layer != "RAW"]
    if invalid:
        raise ValueError(f"lineage parents must be RAW manifests: {invalid}")
    parent_ids = [item.manifest_id for item in raw_manifests]
    rows = _read_jsonl(args.input_jsonl)
    validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
    table, report = build_trading_status_event_table(
        rows, registry_path=registry_path, validator=validator, run_id=args.run_id,
    )
    with MetadataCatalog(args.catalog_path) as catalog:
        manifest, manifest_path = publish_trading_status_event_dataset(
            table, path=args.data_root / "normalized" / "trading_status_events" / f"{args.run_id}.parquet",
            data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id,
            schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=parent_ids,
            parameters={
                "input_file": args.input_jsonl.name,
                "parent_manifest_count": len(parent_ids),
                "sources": sorted({row["source"] for row in rows}),
            },
        )
    print(json.dumps({
        "status": "completed", "dataset": "trading_status_events",
        "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path), "parent_manifest_ids": parent_ids,
        "quality_passed": report.passed,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
