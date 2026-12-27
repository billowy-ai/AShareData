"""Collect and publish one or more dated index constituent snapshots."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.collection.index_constituents import (
    IndexConstituentSnapshotCollector,
    akshare_index_constituent_collector,
    baostock_index_constituent_collector,
    tqcenter_index_constituent_collector,
    normalize_index_constituent_snapshot,
)
from ashare_data.collection.engine import CollectionEngine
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


def _source_adapter(source: str, tqcenter_callable: str | None):
    if source == "tdx_f10":
        from ashare_data.collection.tdx_f10 import TdxF10Client, fetch_tdx_f10_current
        client = TdxF10Client()
        return IndexConstituentSnapshotCollector(
            "tdx_f10", lambda code, day: fetch_tdx_f10_current(code, day, client=client),
            columns={"security_code": "code", "security_name": "name"},
        ), {"security_code": "code", "security_name": "name"}, None
    if source == "baostock":
        return baostock_index_constituent_collector(), {
            "security_code": "code", "security_name": "code_name"
        }, "updateDate"
    if source == "akshare":
        return akshare_index_constituent_collector(), {
            "security_code": "成分券代码", "security_name": "成分券名称",
            "weight": "权重"
        }, None
    if source == "tqcenter":
        if not tqcenter_callable:
            raise ValueError("TQCenter requires --tqcenter-callable module:function until native Windows validation")
        return tqcenter_index_constituent_collector(_callable(tqcenter_callable)), {}, None
    raise ValueError(f"unsupported source: {source}")


def main():
    parser = argparse.ArgumentParser(
        description="Collect dated index constituent snapshots to RAW JSONL and NORMALIZED Parquet."
    )
    parser.add_argument("--source", choices=["baostock", "akshare", "tqcenter", "tdx_f10"], required=True)
    parser.add_argument("--index-codes", nargs="+", required=True)
    parser.add_argument("--snapshot-date", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--tqcenter-callable")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    snapshot_date = date.fromisoformat(args.snapshot_date)
    collector, columns, update_field = _source_adapter(args.source, args.tqcenter_callable)
    registry = CollectorRegistry()
    registry.register(collector)
    data_root = Path(args.data_root).resolve()
    raw_root = Path(args.raw_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()

    with MetadataCatalog(catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"],
        )
        request = CollectionRequest(
            source_id=args.source, dataset_name="index_constituent_snapshots",
            run_id=args.run_id, start_date=snapshot_date, end_date=snapshot_date,
            security_codes=tuple(args.index_codes),
            parameters={"snapshot_date": snapshot_date.isoformat()},
            dataset_version="1.0.0",
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        normalized = []
        collected_at = datetime.now(timezone.utc)
        for index_code in args.index_codes:
            selected = [
                {key: value for key, value in row.items()
                 if key not in {"index_code", "snapshot_date"}}
                for row in raw_rows if row.get("index_code") == index_code
            ]
            normalized.extend(normalize_index_constituent_snapshot(
                selected, index_code=index_code, snapshot_date=snapshot_date,
                source=args.source, collected_at=collected_at, columns=columns,
                source_update_date_field=update_field,
            ))

        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
        )
        table, report = build_dataset_table(
            normalized, dataset_name="index_constituent_snapshots",
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator, run_id=args.run_id,
        )
        existing = [
            item for item in catalog.list_manifests("index_constituent_snapshots")
            if item["run_id"] == args.run_id
        ]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != args.source or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different constituent snapshot request")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published snapshot file failed integrity check: {item.path}")
            print(json.dumps({
                "row_count": old.row_count, "manifest_id": old.manifest_id,
                "raw_manifest_id": raw_result.manifest_id, "reused": True,
            }, ensure_ascii=False, indent=2))
            return

        manifest, manifest_path = publish_dataset(
            table, dataset_name="index_constituent_snapshots",
            path=data_root / "normalized/index_constituent_snapshots" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=[raw_result.manifest_id],
            min_date=snapshot_date, max_date=snapshot_date,
            parameters={
                "snapshot_date": snapshot_date.isoformat(),
                "index_codes": list(args.index_codes),
                "weight_unit_policy": "provider_native",
            },
        )
        print(json.dumps({
            "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
            "manifest_path": str(manifest_path), "raw_manifest_id": raw_result.manifest_id,
            "raw_rows": raw_result.row_count, "reused": False,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
