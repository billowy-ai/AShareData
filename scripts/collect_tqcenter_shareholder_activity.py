#!/usr/bin/env python3
"""Collect TQCenter GPJY activity observations and publish normalized facts."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date
from pathlib import Path

import yaml

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.shareholder_activity import TQCenterShareholderActivityCollector
from ashare_data.dataset_pipeline import build_dataset_table
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.shareholder_mapping import validate_gpjy_field_map
from ashare_data.shareholder_pipeline import publish_shareholder_activity_dataset

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-codes", required=True)
    parser.add_argument("--fields", required=True)
    parser.add_argument("--field-map", type=Path, required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--max-rows-per-security", type=int, default=100000)
    parser.add_argument("--tqcenter-callable")
    parser.add_argument("--tqcenter-initialize-path", type=Path, default=Path(__file__).resolve())
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    codes = tuple(dict.fromkeys(item.strip().upper() for item in args.security_codes.split(",") if item.strip()))
    fields = tuple(dict.fromkeys(item.strip().upper() for item in args.fields.split(",") if item.strip()))
    if not 1 <= len(codes) <= 10 or not fields:
        raise SystemExit("provide 1..10 securities and at least one GPJY field")
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end or args.max_rows_per_security < 1:
        raise SystemExit("invalid date range or row limit")
    with args.field_map.open("r", encoding="utf-8") as stream:
        field_map = validate_gpjy_field_map(yaml.safe_load(stream))
    missing = sorted(set(fields) - set(field_map["fields"]))
    if missing:
        raise SystemExit(f"field map is missing GPJY fields: {missing}")

    fetcher = None
    if args.tqcenter_callable:
        module_name, separator, attribute = args.tqcenter_callable.partition(":")
        if not separator or not module_name or not attribute:
            raise SystemExit("--tqcenter-callable must use module.path:attribute")
        fetcher = getattr(importlib.import_module(module_name), attribute)
        if not callable(fetcher):
            raise SystemExit("--tqcenter-callable does not resolve to a callable")
    collector = TQCenterShareholderActivityCollector(
        fetcher, initialize_path=args.tqcenter_initialize_path,
    )
    collectors = CollectorRegistry()
    collectors.register(collector)
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="shareholder_activity_raw",
        run_id=args.run_id, start_date=start, end_date=end,
        security_codes=codes,
        parameters={"field_list": list(fields), "max_rows_per_security": args.max_rows_per_security},
    )
    source_registry_path = ROOT / "configs" / "sources" / "registry.yaml"
    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(source_registry_path))
        engine = CollectionEngine(
            registry_path=source_registry_path, raw_root=args.raw_root,
            manifest_root=args.manifest_root, catalog=catalog,
            collectors=collectors, code_version=args.code_version,
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if not raw_rows:
            print(json.dumps({"status":"no_source_rows","raw_manifest_id":raw_result.manifest_id},indent=2))
            return 0
        registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
        validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
        table, report = build_dataset_table(
            map_rows(raw_rows, field_map), dataset_name="shareholder_activity_facts",
            registry_path=registry_path, validator=validator, run_id=args.run_id,
        )
        manifest, manifest_path = publish_shareholder_activity_dataset(
            table, data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id, schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            raw_manifest_id=raw_result.manifest_id,
            field_map_version=field_map["field_map_version"], requested_fields=fields,
        )
    print(json.dumps({
        "status":"completed","dataset":"shareholder_activity_facts",
        "raw_row_count":raw_result.row_count,"fact_count":table.num_rows,
        "raw_manifest_id":raw_result.manifest_id,"normalized_manifest_id":manifest.manifest_id,
        "manifest_path":str(manifest_path),"quality_passed":report.passed,
    },ensure_ascii=False,indent=2))


def map_rows(raw_rows, field_map):
    from ashare_data.shareholder_mapping import map_tqcenter_gpjy_rows
    from datetime import datetime, timezone
    return map_tqcenter_gpjy_rows(raw_rows,field_map=field_map,collected_at=datetime.now(timezone.utc))


if __name__ == "__main__":
    main()
