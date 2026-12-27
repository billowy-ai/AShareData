"""Publish TDX F10 index adjustment records or daily valuation observations."""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.tdx_f10 import (
    TdxF10AdjustmentCollector, TdxF10ValuationCollector,
    normalize_tdx_f10_adjustments, normalize_tdx_f10_valuation,
)
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["adjustments", "valuation"], required=True)
    parser.add_argument("--index-codes", nargs="+", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--period", choices=["1y", "3y", "5y", "10y", "all"], default="all")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    start = date.fromisoformat(args.start_date) if args.start_date else None
    end = date.fromisoformat(args.end_date) if args.end_date else None
    if args.dataset == "valuation" and (not start or not end):
        parser.error("valuation requires --start-date and --end-date")
    if args.dataset == "adjustments" and (start or end):
        parser.error("adjustments collects the full provider record and takes no dates")
    collector = TdxF10AdjustmentCollector() if args.dataset == "adjustments" else TdxF10ValuationCollector()
    normalize = normalize_tdx_f10_adjustments if args.dataset == "adjustments" else normalize_tdx_f10_valuation
    registry = CollectorRegistry()
    registry.register(collector)
    schema_path = ROOT / "configs/schemas/registry.yaml"
    data_root = Path(args.data_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    request = CollectionRequest(
        source_id="tdx_f10", dataset_name=collector.dataset_name, run_id=args.run_id,
        start_date=start, end_date=end, security_codes=tuple(args.index_codes),
        parameters={"period": args.period} if args.dataset == "valuation" else {},
    )
    with MetadataCatalog(Path(args.catalog_path).resolve()) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=Path(args.raw_root).resolve(), manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
            schema_registry_version=load_registry(schema_path)["schema_registry_version"],
        )
        raw = engine.run(request)
        raw_manifest = read_manifest(raw.manifest_path)
        records = [json.loads(line) for line in raw.raw_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = normalize(records, collected_at=raw_manifest.collected_at)
        validator = QualityValidator(schema_path, ROOT / "configs/quality/rules.yaml")
        table, report = build_dataset_table(
            rows, dataset_name=collector.dataset_name, registry_path=schema_path,
            validator=validator, run_id=args.run_id,
        )
        manifest, path = publish_dataset(
            table, dataset_name=collector.dataset_name,
            path=data_root / "normalized" / collector.dataset_name / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id="tdx_f10", run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=schema_path, code_version=args.code_version,
            quality_report=report, parent_manifest_ids=[raw.manifest_id],
            min_date=min(r["trade_date" if args.dataset == "valuation" else "reported_in_date"] for r in rows),
            max_date=max(r["trade_date" if args.dataset == "valuation" else "reported_in_date"] for r in rows),
            parameters={"index_codes": args.index_codes, "period": args.period if args.dataset == "valuation" else None},
        )
        print(json.dumps({"rows": table.num_rows, "manifest_id": manifest.manifest_id,
                          "manifest_path": str(path), "raw_manifest_id": raw.manifest_id},
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
