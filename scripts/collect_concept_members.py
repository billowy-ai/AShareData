"""Collect bounded current concept-board member snapshots into RAW and NORMALIZED layers."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from ashare_data.collection.concepts import (
    fetch_akshare_concept_members,
    normalize_concept_member_snapshot,
)
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.sector_membership import native_tqcenter_sector_fetcher
from ashare_data.collection.protocol import BaseCollector, CollectionRequest, CollectorRegistry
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


class RawConceptSnapshotCollector(BaseCollector):
    """Keep provider-native member rows in RAW; normalize only after RAW publication."""
    dataset_name = "concept_member_snapshots"

    def __init__(self, source_id, fetch_one, member_code_column):
        self.source_id, self.fetch_one = source_id, fetch_one
        self.member_code_column = member_code_column

    def collect(self, request):
        params = request.parameters
        total = 0
        for code in params["concept_codes"]:
            fetch_key = code if self.source_id == "tqcenter" else params["concept_name_by_code"].get(code, code)
            rows = list(self.fetch_one(fetch_key))
            if not rows:
                raise ValueError(f"empty concept membership response: {code}")
            for row in rows:
                if self.member_code_column not in row:
                    raise ValueError(f"provider member field missing: {self.member_code_column}")
                total += 1
                if total > params["max_rows"]:
                    raise ValueError(f"concept snapshot batch exceeds max_rows={params['max_rows']}")
                yield {
                    "concept_code": code,
                    "concept_name": params["concept_name_by_code"].get(code, code),
                    "provider_row": dict(row),
                    "member_code": row[self.member_code_column],
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("akshare", "tqcenter"), required=True)
    parser.add_argument("--taxonomy", required=True)
    parser.add_argument("--taxonomy-version", required=True)
    parser.add_argument("--snapshot-date", required=True)
    parser.add_argument("--concept-codes", required=True, help="Comma-separated selected concept codes; maximum 20")
    parser.add_argument("--concept-names", help="AKShare JSON mapping concept code to Eastmoney concept name")
    parser.add_argument("--tqcenter-callable", help="Optional custom TQCenter module:function accepting a block code")
    parser.add_argument("--tqcenter-verified-codes", help="Comma-separated block codes checked against local get_sector_list")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--member-code-column", default="代码")
    parser.add_argument("--max-rows", type=int, default=10_000)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    snapshot_date = date.fromisoformat(args.snapshot_date)
    codes = [v.strip().upper() for v in args.concept_codes.split(",") if v.strip()]
    if not codes or len(codes) > 20 or len(codes) != len(set(codes)):
        raise SystemExit("--concept-codes must contain 1..20 unique concept codes")
    if args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")
    if args.source == "akshare":
        if snapshot_date != datetime.now(ZoneInfo("Asia/Shanghai")).date():
            raise SystemExit("AKShare concept endpoint is current-only; --snapshot-date must be today in Asia/Shanghai")
        if not args.concept_names:
            raise SystemExit("AKShare requires --concept-names JSON code-to-name mapping")
        names = json.loads(args.concept_names)
        if not isinstance(names, dict) or set(codes) - set(names):
            raise SystemExit("--concept-names must map every requested concept code to a name")
        fetch_one = fetch_akshare_concept_members
        member_column = "代码"
    else:
        if args.taxonomy != "tdx_concept":
            raise SystemExit("native TQCenter concept source requires --taxonomy tdx_concept")
        if snapshot_date != datetime.now(ZoneInfo("Asia/Shanghai")).date():
            raise SystemExit("TQCenter get_stock_list_in_sector is current-only; --snapshot-date must be today in Asia/Shanghai")
        verified = [v.strip().upper() for v in (args.tqcenter_verified_codes or "").split(",") if v.strip()]
        if not verified or set(codes) - set(verified):
            raise SystemExit("TQCenter requires --tqcenter-verified-codes covering every requested block code")
        if len(codes) > 10:
            raise SystemExit("TQCenter local membership collection is limited to 10 blocks per run")
        names = json.loads(args.concept_names) if args.concept_names else {}
        fetch_one = (
            _callable(args.tqcenter_callable) if args.tqcenter_callable
            else native_tqcenter_sector_fetcher(
                taxonomy="tdx_concept", snapshot_date=snapshot_date,
                verified_block_codes=verified,
                initialize_path=args.tqcenter_initialize_path,
                max_members=min(args.max_rows, 10000),
            )
        )
        member_column = args.member_code_column if args.tqcenter_callable else "Code"

    collector = RawConceptSnapshotCollector(args.source, fetch_one, member_column)
    registry = CollectorRegistry()
    registry.register(collector)
    data_root, raw_root = Path(args.data_root).resolve(), Path(args.raw_root).resolve()
    manifest_root, catalog_path = Path(args.manifest_root).resolve(), Path(args.catalog_path).resolve()
    request = CollectionRequest(
        source_id=args.source, dataset_name="concept_member_snapshots",
        run_id=args.run_id, parameters={
            "concept_codes": codes, "concept_name_by_code": names,
            "snapshot_date": snapshot_date, "max_rows": args.max_rows,
        },
    )

    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"], max_retries=0,
        )
        raw_result = engine.run(request)
        raw_rows = [json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        collected_at = datetime.now(timezone.utc)
        normalized = []
        for code in codes:
            selected = [row for row in raw_rows if row["concept_code"] == code]
            normalized.extend(normalize_concept_member_snapshot(
                [{"member_code": row["member_code"],
                  "source_record_id": row["provider_row"].get("source_record_id") or row["provider_row"].get("代码"),
                  "source_update_date": row["provider_row"].get("source_update_date")}
                 for row in selected],
                taxonomy=args.taxonomy, taxonomy_version=args.taxonomy_version,
                concept_code=code, snapshot_date=snapshot_date,
                source=args.source, collected_at=collected_at,
                available_at=collected_at, max_rows=args.max_rows,
            ))
        validator = QualityValidator(ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml")
        table, report = build_dataset_table(
            normalized, dataset_name="concept_member_snapshots",
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator, run_id=args.run_id, max_rows=args.max_rows,
        )
        existing = [item for item in catalog.list_manifests("concept_member_snapshots")
                    if item["run_id"] == args.run_id]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != args.source or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different concept snapshot")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published concept file failed integrity check: {item.path}")
            print(json.dumps({"row_count": old.row_count, "manifest_id": old.manifest_id,
                              "raw_manifest_id": raw_result.manifest_id, "reused": True}, indent=2))
            return
        manifest, manifest_path = publish_dataset(
            table, dataset_name="concept_member_snapshots",
            path=data_root / "normalized" / "concept_member_snapshots" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=[raw_result.manifest_id],
            min_date=snapshot_date, max_date=snapshot_date,
            parameters={"taxonomy": args.taxonomy, "taxonomy_version": args.taxonomy_version,
                        "concept_codes": codes, "snapshot_date": snapshot_date.isoformat(),
                        "max_rows": args.max_rows},
        )
        print(json.dumps({"row_count": table.num_rows, "manifest_id": manifest.manifest_id,
                          "manifest_path": str(manifest_path), "raw_manifest_id": raw_result.manifest_id,
                          "raw_rows": raw_result.row_count, "reused": False}, indent=2))


if __name__ == "__main__":
    main()
