#!/usr/bin/env python3
"""Collect TQCenter professional financial rows and publish PIT financial facts."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.financial_data import TQCenterFinancialDataCollector
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.financial_pipeline import publish_financial_facts_dataset
from ashare_data.financial_mapping import validate_financial_field_map

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-codes", required=True)
    parser.add_argument("--fields", required=True, help="Comma-separated FN codes")
    parser.add_argument("--field-map", type=Path, required=True, help="YAML/JSON explicit FN semantic mapping")
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date")
    parser.add_argument("--report-type", choices=("announce_time", "tag_time"), default="announce_time")
    parser.add_argument("--tqcenter-callable", help="Optional injected callable module.path:attribute")
    parser.add_argument("--tqcenter-initialize-path", type=Path, default=Path(__file__).resolve())
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--max-rows-per-security", type=int, default=10000)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    codes = tuple(dict.fromkeys(item.strip().upper() for item in args.security_codes.split(",") if item.strip()))
    fields = tuple(dict.fromkeys(item.strip().upper() for item in args.fields.split(",") if item.strip()))
    if not 1 <= len(codes) <= 10:
        raise SystemExit("TQCenter financial request requires 1..10 securities per run")
    if not fields:
        raise SystemExit("--fields must not be empty")
    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date) if args.end_date else None
    if end is not None and start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.max_rows_per_security < 1:
        raise SystemExit("--max-rows-per-security must be positive")
    with args.field_map.open("r", encoding="utf-8") as stream:
        field_map = validate_financial_field_map(yaml.safe_load(stream))
    missing_map = sorted(set(fields) - set(field_map["fields"]))
    if missing_map:
        raise SystemExit(f"field map is missing requested FN fields: {missing_map}")

    fetcher = None
    if args.tqcenter_callable:
        module_name, separator, attribute = args.tqcenter_callable.partition(":")
        if not separator or not module_name or not attribute:
            raise SystemExit("--tqcenter-callable must use module.path:attribute")
        fetcher = getattr(importlib.import_module(module_name), attribute)
        if not callable(fetcher):
            raise SystemExit("--tqcenter-callable does not resolve to a callable")
    collector = TQCenterFinancialDataCollector(
        fetcher, initialize_path=args.tqcenter_initialize_path,
    )
    collectors = CollectorRegistry()
    collectors.register(collector)
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="financial_statements_raw",
        run_id=args.run_id, start_date=start, end_date=end,
        security_codes=codes,
        parameters={
            "field_list": list(fields), "report_type": args.report_type,
            "max_rows_per_security": args.max_rows_per_security,
        },
    )
    source_registry = load_source_registry(ROOT / "configs" / "sources" / "registry.yaml")
    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(source_registry)
        engine = CollectionEngine(
            registry_path=ROOT / "configs" / "sources" / "registry.yaml",
            raw_root=args.raw_root, manifest_root=args.manifest_root,
            catalog=catalog, collectors=collectors, code_version=args.code_version,
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if not raw_rows:
            print(json.dumps({
                "status": "no_source_rows", "raw_manifest_id": raw_result.manifest_id,
                "raw_row_count": raw_result.row_count,
            }, ensure_ascii=False, indent=2))
            return 0
        registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
        validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
        table, report = build_financial_facts_table(
            raw_rows, field_map=field_map, registry_path=registry_path,
            validator=validator, run_id=args.run_id,
        )
        manifest, manifest_path = publish_financial_facts_dataset(
            table, data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id, schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            raw_manifest_id=raw_result.manifest_id,
            field_map_version=field_map["field_map_version"],
            requested_fields=fields, report_type=args.report_type,
        )
    print(json.dumps({
        "status": "completed", "dataset": "financial_facts",
        "raw_row_count": raw_result.row_count, "fact_count": table.num_rows,
        "raw_manifest_id": raw_result.manifest_id,
        "normalized_manifest_id": manifest.manifest_id,
        "normalized_manifest_path": str(manifest_path),
        "field_map_version": field_map["field_map_version"],
        "quality_passed": report.passed,
        "pit_available_at_policy": "announcement_date_end_of_day_asia_shanghai",
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
