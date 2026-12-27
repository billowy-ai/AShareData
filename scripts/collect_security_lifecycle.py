#!/usr/bin/env python3
"""Publish A-share lifecycle events from existing TQCenter RAW, BaoStock and AKShare."""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.lifecycle import (
    AKShareDelistingCollector, BaoStockLifecycleCollector,
)
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.metadata import MetadataCatalog, read_manifest
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema.registry import load_registry
from ashare_data.security_pipeline import (
    build_lifecycle_event_table, publish_lifecycle_event_dataset,
)

ROOT = Path(__file__).resolve().parents[1]


def _read_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _tqcenter_inputs(catalog, *, raw_root: Path, snapshot_id: str):
    matches = []
    for item in catalog.list_manifests("raw_security_master"):
        manifest = read_manifest(item["manifest_path"])
        params = manifest.parameters or {}
        if (params.get("user_parameters") or {}).get("snapshot_id") != snapshot_id:
            continue
        if manifest.source_id != "tqcenter":
            continue
        if len(manifest.files) != 1:
            raise ValueError(f"unexpected RAW file count in manifest {manifest.manifest_id}")
        raw_path = raw_root / manifest.files[0].path
        rows = _read_jsonl(raw_path)
        matches.append((manifest.manifest_id, rows))
    if not matches:
        raise ValueError(
            f"no existing TQCenter security_master RAW batches found for snapshot_id={snapshot_id!r}"
        )
    records = [row for _, batch in sorted(matches) for row in batch]
    if not records:
        raise ValueError(f"TQCenter snapshot {snapshot_id!r} contains no security records")
    return records, [manifest_id for manifest_id, _ in matches]


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tqcenter-snapshot-id",
                        help="Reuse this existing collect_security_master --all-a-shares run; no TQCenter call is made")
    parser.add_argument("--providers", default="tqcenter,baostock,akshare",
                        help="Comma-separated providers: tqcenter,baostock,akshare")
    parser.add_argument("--baostock-codes", nargs="+",
                        help="Optional CODE.EXCHANGE list for a bounded BaoStock basic-info query")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("lifecycle-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    providers = {item.strip().lower() for item in args.providers.split(",") if item.strip()}
    unknown = providers - {"tqcenter", "baostock", "akshare"}
    if not providers or unknown:
        parser.error(f"unsupported providers: {sorted(unknown)}")
    if "tqcenter" in providers and not args.tqcenter_snapshot_id:
        parser.error("--tqcenter-snapshot-id is required when tqcenter is selected")
    if args.baostock_codes and "baostock" not in providers:
        parser.error("--baostock-codes requires the baostock provider")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.run_id):
        parser.error("--run-id must be 1..80 safe characters")
    args.providers = providers
    return args


def main():
    args = parse_args()
    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    schema_registry = load_registry(registry_path)
    validator = QualityValidator(registry_path, ROOT / "configs" / "quality" / "rules.yaml")
    collectors = CollectorRegistry()
    if "baostock" in args.providers:
        collectors.register(BaoStockLifecycleCollector())
    if "akshare" in args.providers:
        collectors.register(AKShareDelistingCollector())

    parent_ids = []
    records_by_source = {}
    with MetadataCatalog(args.catalog_path) as catalog:
        if "tqcenter" in args.providers:
            tq_rows, tq_parents = _tqcenter_inputs(
                catalog, raw_root=args.raw_root, snapshot_id=args.tqcenter_snapshot_id,
            )
            records_by_source["tqcenter"] = tq_rows
            parent_ids.extend(tq_parents)

        if "baostock" in args.providers or "akshare" in args.providers:
            engine = CollectionEngine(
                registry_path=ROOT / "configs" / "sources" / "registry.yaml",
                raw_root=args.raw_root, manifest_root=args.manifest_root,
                catalog=catalog, collectors=collectors,
                code_version=args.code_version,
                schema_registry_version=schema_registry["schema_registry_version"],
                max_retries=0,
            )
            if "baostock" in args.providers:
                request = CollectionRequest(
                    "baostock", "security_lifecycle_source", f"{args.run_id[:60]}-baostock",
                    security_codes=tuple(args.baostock_codes or ()),
                    parameters={"endpoint": "query_stock_basic", "filter": "type=1",
                                "scope": "specified_codes" if args.baostock_codes else "all"},
                )
                raw_result = engine.run(request)
                records_by_source["baostock"] = _read_jsonl(raw_result.raw_file)
                parent_ids.append(raw_result.manifest_id)
            if "akshare" in args.providers:
                request = CollectionRequest(
                    "akshare", "security_lifecycle_source", f"{args.run_id[:60]}-akshare",
                    parameters={
                        "endpoints": ["stock_info_sh_delist", "stock_info_sz_delist"],
                        "scope": "A-share delisting lists; B-share rows retained RAW but excluded from normalized events",
                    },
                )
                raw_result = engine.run(request)
                records_by_source["akshare"] = _read_jsonl(raw_result.raw_file)
                parent_ids.append(raw_result.manifest_id)

        table, quality_report, conflicts = build_lifecycle_event_table(
            records_by_source, registry_path=registry_path,
            validator=validator, run_id=args.run_id,
        )
        target = args.data_root / "normalized" / "security_lifecycle_events" / f"{args.run_id}.parquet"
        manifest, manifest_path = publish_lifecycle_event_dataset(
            table, path=target, data_root=args.data_root,
            manifest_root=args.manifest_root, catalog=catalog,
            run_id=args.run_id,
            schema_registry_version=schema_registry["schema_registry_version"],
            code_version=args.code_version, quality_report=quality_report,
            parent_manifest_ids=parent_ids,
            parameters={
                "providers": sorted(args.providers),
                "tqcenter_snapshot_id": args.tqcenter_snapshot_id,
                "baostock_codes": args.baostock_codes,
                "date_conflict_count": len(conflicts),
                "date_conflicts": conflicts,
                "policy": "retain_source_observations; never silently choose a winning date",
            },
        )
    print(json.dumps({
        "status": "completed", "dataset": "security_lifecycle_events",
        "row_count": table.num_rows, "date_conflict_count": len(conflicts),
        "manifest_id": manifest.manifest_id, "manifest_path": str(manifest_path),
        "parent_manifest_ids": parent_ids,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
