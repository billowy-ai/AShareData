#!/usr/bin/env python3
"""Collect BaoStock quarterly statement data and publish PIT financial facts."""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

import yaml

from ashare_data.collection.baostock_financial import BaoStockFinancialDataCollector
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.financial_mapping import validate_financial_field_map
from ashare_data.financial_pipeline import (
    build_baostock_financial_facts_table, publish_financial_facts_dataset,
)
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]
METHODS = (
    "query_profit_data", "query_operation_data", "query_growth_data",
    "query_balance_data", "query_cash_flow_data", "query_dupont_data",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-codes", required=True)
    parser.add_argument("--statement-method", choices=METHODS, required=True)
    parser.add_argument("--fields", required=True, help="Comma-separated BaoStock result field names")
    parser.add_argument("--field-map", type=Path, required=True, help="Explicit metric/unit mapping YAML")
    parser.add_argument("--start-date", required=True, help="Report-period lower bound")
    parser.add_argument("--end-date", required=True, help="Report-period upper bound")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--max-rows-per-security", type=int, default=10000)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    codes = tuple(dict.fromkeys(item.strip().upper() for item in args.security_codes.split(",") if item.strip()))
    fields = tuple(dict.fromkeys(item.strip() for item in args.fields.split(",") if item.strip()))
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if not codes or not fields or start > end or args.max_rows_per_security < 1:
        raise SystemExit("invalid security codes, fields, date range, or row limit")
    with args.field_map.open("r", encoding="utf-8") as stream:
        field_map = validate_financial_field_map(yaml.safe_load(stream), require_fn=False)
    missing = sorted(set(fields) - set(field_map["fields"]))
    if missing:
        raise SystemExit(f"field map is missing BaoStock fields: {missing}")

    collector = BaoStockFinancialDataCollector()
    collectors = CollectorRegistry()
    collectors.register(collector)
    request = CollectionRequest(
        source_id="baostock", dataset_name="financial_statements_raw",
        run_id=args.run_id, start_date=start, end_date=end,
        security_codes=codes,
        parameters={
            "query_method": args.statement_method, "field_list": list(fields),
            "max_rows_per_security": args.max_rows_per_security,
        },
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
            print(json.dumps({
                "status": "no_source_rows", "raw_manifest_id": raw_result.manifest_id,
                "raw_row_count": raw_result.row_count,
            }, ensure_ascii=False, indent=2))
            return 0
        registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
        validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
        table, report = build_baostock_financial_facts_table(
            raw_rows, field_map=field_map, registry_path=registry_path,
            validator=validator, run_id=args.run_id,
        )
        manifest, manifest_path = publish_financial_facts_dataset(
            table, data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id, schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            raw_manifest_id=raw_result.manifest_id,
            field_map_version=field_map["field_map_version"],
            requested_fields=fields, report_type=args.statement_method,
            source_id="baostock",
        )
    print(json.dumps({
        "status": "completed", "dataset": "financial_facts",
        "source": "baostock", "statement_method": args.statement_method,
        "raw_row_count": raw_result.row_count, "fact_count": table.num_rows,
        "raw_manifest_id": raw_result.manifest_id,
        "normalized_manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path),
        "field_map_version": field_map["field_map_version"],
        "quality_passed": report.passed,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
