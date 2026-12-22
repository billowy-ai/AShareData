#!/usr/bin/env python3
"""Publish human-reviewed risk events linked to registered CNINFO announcements."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.security_events_pipeline import (
    build_security_events_table, publish_security_events_dataset,
)

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-jsonl", type=Path, required=True)
    parser.add_argument("--parent-manifest", action="append", required=True,
                        help="Registered security_event_announcements Manifest ID")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    with args.input_jsonl.open("r", encoding="utf-8") as stream:
        approved = [json.loads(line) for line in stream if line.strip()]
    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs" / "sources" / "registry.yaml"))
        registered = {
            item["manifest_id"]: item
            for item in catalog.list_manifests("security_event_announcements")
        }
        announcement_rows = []
        for manifest_id in args.parent_manifest:
            manifest = registered.get(manifest_id)
            if manifest is None or manifest["source_id"] != "cninfo" or manifest["quality_status"] != "passed":
                raise ValueError(f"parent is not a quality-passed CNINFO announcement Manifest: {manifest_id}")
            for file_item in catalog.list_files(manifest_id):
                if file_item["file_path"].endswith(".parquet"):
                    path = args.data_root / file_item["file_path"]
                    if not path.is_file():
                        raise FileNotFoundError(path)
                    announcement_rows.extend(pq.read_table(path).to_pylist())
        if not announcement_rows:
            raise ValueError("parent announcement Manifests contain no Parquet evidence")
        table, report = build_security_events_table(
            approved, announcement_rows=announcement_rows,
            registry_path=registry_path, validator=validator, run_id=args.run_id,
        )
        manifest, manifest_path = publish_security_events_dataset(
            table, data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id, schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=args.parent_manifest,
            parameters={
                "parent_announcement_manifest_count": len(args.parent_manifest),
                "approved_input_file": args.input_jsonl.name,
                "event_types": sorted(set(table["event_type"].to_pylist())),
            },
        )
    print(json.dumps({
        "status": "completed", "dataset": "security_events",
        "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path),
        "parent_manifest_ids": args.parent_manifest,
        "quality_passed": report.passed,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
