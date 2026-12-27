"""Collect bounded industry membership snapshots into RAW and NORMALIZED layers.

This entry point collects only source-observed current membership. It never
converts a snapshot date into a business-effective date.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.sector_membership import native_tqcenter_sector_fetcher
from ashare_data.collection.industry_members import (
    IndustryMemberSnapshotCollector,
    akshare_industry_member_collector,
    normalize_industry_member_snapshot,
)
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]


def _callable(spec: str):
    module_name, separator, attribute = spec.partition(":")
    if not separator:
        raise ValueError("callable must use module:function syntax")
    value = getattr(importlib.import_module(module_name), attribute)
    if not callable(value):
        raise TypeError(f"configured object is not callable: {spec}")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("akshare", "tqcenter"), required=True)
    parser.add_argument("--classification-system", required=True)
    parser.add_argument("--classification-version", required=True)
    parser.add_argument("--snapshot-date", required=True, help="Date represented by the provider snapshot")
    parser.add_argument("--industry-codes", required=True, help="Comma-separated industry codes; keep the request bounded")
    parser.add_argument("--industry-names", help="AKShare JSON mapping industry code to Eastmoney industry name")
    parser.add_argument("--tqcenter-callable", help="Optional custom TQCenter module:function accepting industry_code")
    parser.add_argument("--tqcenter-verified-codes", help="Comma-separated block codes checked against local get_sector_list")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--member-code-column", default="member_code")
    parser.add_argument("--max-rows", type=int, default=100_000)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    snapshot_date = date.fromisoformat(args.snapshot_date)
    codes = [value.strip().upper() for value in args.industry_codes.split(",") if value.strip()]
    if not codes or len(codes) != len(set(codes)):
        raise SystemExit("--industry-codes must be non-empty and unique")
    if args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")

    if args.source == "akshare":
        if not args.industry_names:
            raise SystemExit("AKShare requires --industry-names JSON code-to-name mapping")
        names = json.loads(args.industry_names)
        if not isinstance(names, dict) or set(codes) - set(names):
            raise SystemExit("--industry-names must map every requested industry code to a name")
        collector = akshare_industry_member_collector(names)
    else:
        if snapshot_date != datetime.now(ZoneInfo("Asia/Shanghai")).date():
            raise SystemExit("TQCenter get_stock_list_in_sector is current-only; --snapshot-date must be today in Asia/Shanghai")
        if args.classification_system != "tdx_industry":
            raise SystemExit("native TQCenter industry source requires --classification-system tdx_industry")
        verified = [v.strip().upper() for v in (args.tqcenter_verified_codes or "").split(",") if v.strip()]
        if not verified or set(codes) - set(verified):
            raise SystemExit("TQCenter requires --tqcenter-verified-codes covering every requested block code")
        if len(codes) > 10:
            raise SystemExit("TQCenter local membership collection is limited to 10 blocks per run")
        fetch_one = (
            _callable(args.tqcenter_callable) if args.tqcenter_callable
            else native_tqcenter_sector_fetcher(
                taxonomy="tdx_industry", snapshot_date=snapshot_date,
                verified_block_codes=verified,
                initialize_path=args.tqcenter_initialize_path,
                max_members=min(args.max_rows, 10000),
            )
        )
        collector = IndustryMemberSnapshotCollector(
            "tqcenter", fetch_one,
            member_code_column="Code" if not args.tqcenter_callable else args.member_code_column,
        )

    registry = CollectorRegistry()
    registry.register(collector)
    data_root, raw_root = Path(args.data_root).resolve(), Path(args.raw_root).resolve()
    manifest_root, catalog_path = Path(args.manifest_root).resolve(), Path(args.catalog_path).resolve()
    request = CollectionRequest(
        source_id=args.source, dataset_name="industry_member_snapshots",
        run_id=args.run_id, parameters={
            "industry_codes": codes, "snapshot_date": snapshot_date,
            "max_rows": args.max_rows,
            "classification_system": args.classification_system,
            "classification_version": args.classification_version,
        },
    )

    with MetadataCatalog(catalog_path) as catalog:
        source_registry = load_source_registry(ROOT / "configs/sources/registry.yaml")
        catalog.register_source_registry(source_registry)
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"], max_retries=0,
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        collected_at = datetime.now(timezone.utc)
        normalized = normalize_industry_member_snapshot(
            raw_rows, classification_system=args.classification_system,
            classification_version=args.classification_version,
            snapshot_date=snapshot_date, source=args.source,
            collected_at=collected_at, available_at=collected_at,
            max_rows=args.max_rows,
        )
        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
        )
        table, report = build_dataset_table(
            normalized, dataset_name="industry_member_snapshots",
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator, run_id=args.run_id,
        )
        existing = [
            item for item in catalog.list_manifests("industry_member_snapshots")
            if item["run_id"] == args.run_id
        ]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != args.source or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different membership snapshot")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published membership file failed integrity check: {item.path}")
            print(json.dumps({
                "row_count": old.row_count, "manifest_id": old.manifest_id,
                "raw_manifest_id": raw_result.manifest_id, "reused": True,
            }, ensure_ascii=False, indent=2))
            return

        manifest, manifest_path = publish_dataset(
            table, dataset_name="industry_member_snapshots",
            path=data_root / "normalized" / "industry_member_snapshots" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=[raw_result.manifest_id],
            min_date=snapshot_date, max_date=snapshot_date,
            parameters={
                "classification_system": args.classification_system,
                "classification_version": args.classification_version,
                "industry_codes": codes, "snapshot_date": snapshot_date.isoformat(),
                "max_rows": args.max_rows,
            },
        )
        print(json.dumps({
            "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
            "manifest_path": str(manifest_path),
            "raw_manifest_id": raw_result.manifest_id,
            "raw_rows": raw_result.row_count, "reused": False,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
