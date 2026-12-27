"""Discover mainland A-share stocks and collect their TQCenter security details."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.security_master import (
    TQCenterAShareUniverseCollector, TQCenterBatchSecurityMasterCollector,
    TQCENTER_SECURITY_COLUMNS,
)
from ashare_data.metadata import MetadataCatalog, read_manifest
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema.registry import load_registry
from ashare_data.security_pipeline import build_security_table, publish_security_dataset

ROOT = Path(__file__).resolve().parents[1]
_CODE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_BATCH_SIZE = 10


def _codes(args) -> tuple[str, ...]:
    if args.security_codes:
        values = args.security_codes.split(",")
    else:
        values = []
        for line in Path(args.codes_file).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                values.extend(line.split(","))
    codes = tuple(dict.fromkeys(value.strip().upper() for value in values if value.strip()))
    if not codes or any(not _CODE.fullmatch(code) for code in codes):
        raise ValueError("codes must be explicit NNNNNN.SH/SZ/BJ values")
    return codes


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--security-codes", help="Explicit comma-separated security codes")
    group.add_argument("--codes-file", help="UTF-8 file with one or more comma-separated codes per line")
    group.add_argument("--all-a-shares", action="store_true",
                       help="Discover SH/SZ A-shares (market 50) plus BSE A-shares (market 53)")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("tq-security-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    if not _RUN_ID.fullmatch(args.run_id):
        parser.error("--run-id must be 1-80 safe characters")
    return args


def main() -> int:
    args = parse_args()
    codes = () if args.all_a_shares else _codes(args)
    chunks = [codes[offset:offset + _BATCH_SIZE] for offset in range(0, len(codes), _BATCH_SIZE)]
    registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
    schema_registry = load_registry(registry_path)
    validator = QualityValidator(
        registry_path, ROOT / "configs" / "quality" / "rules.yaml",
    )
    collectors = CollectorRegistry()
    collectors.register(TQCenterBatchSecurityMasterCollector(
        initialize_path=args.tqcenter_initialize_path,
    ))
    collectors.register(TQCenterAShareUniverseCollector(
        initialize_path=args.tqcenter_initialize_path,
    ))
    args.data_root.mkdir(parents=True, exist_ok=True)
    args.manifest_root.mkdir(parents=True, exist_ok=True)

    batch_results = []
    with MetadataCatalog(args.catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs" / "sources" / "registry.yaml",
            raw_root=args.data_root / "raw",
            manifest_root=args.manifest_root,
            catalog=catalog, collectors=collectors,
            code_version=args.code_version,
            schema_registry_version=schema_registry["schema_registry_version"],
            max_retries=0,
        )
        universe_raw_manifest_id = None
        if args.all_a_shares:
            universe_run_id = f"{args.run_id[:55]}-universe"
            universe_request = CollectionRequest(
                "tqcenter", "security_universe", universe_run_id,
                parameters={"snapshot_id": args.run_id, "market": "50+53", "list_type": 1},
            )
            universe_result = engine.run(universe_request)
            universe_raw_manifest_id = universe_result.manifest_id
            with universe_result.raw_file.open(encoding="utf-8") as stream:
                universe_rows = [json.loads(line) for line in stream if line.strip()]
            codes = tuple(row["security_code"] for row in universe_rows)
            if not codes or len(set(codes)) != len(codes):
                raise ValueError("TQCenter all-A-share universe is empty or contains duplicate codes")
            chunks = [codes[offset:offset + _BATCH_SIZE]
                      for offset in range(0, len(codes), _BATCH_SIZE)]

        for index, batch_codes in enumerate(chunks, start=1):
            run_hash = hashlib.sha256(args.run_id.encode("utf-8")).hexdigest()[:8]
            batch_run_id = f"{args.run_id[:55]}-{run_hash}-b{index:04d}"
            request = CollectionRequest(
                "tqcenter", "security_master", batch_run_id,
                security_codes=batch_codes,
                parameters={
                    "snapshot_id": args.run_id,
                    "batch_index": index,
                    "batch_count": len(chunks),
                },
            )
            raw_result = engine.run(request)
            with raw_result.raw_file.open(encoding="utf-8") as stream:
                raw_rows = [json.loads(line) for line in stream if line.strip()]
            table, quality_report = build_security_table(
                raw_rows, source="tqcenter", columns=TQCENTER_SECURITY_COLUMNS,
                registry_path=registry_path, validator=validator,
                run_id=batch_run_id, status="unknown",
                security_type="stock" if args.all_a_shares else "unknown",
            )

            existing = next((
                item for item in catalog.list_manifests("security_master")
                if item["run_id"] == batch_run_id
            ), None)
            if existing:
                manifest = read_manifest(existing["manifest_path"])
                if (manifest.parent_manifest_ids != (raw_result.manifest_id,)
                        or manifest.parameters.get("snapshot_id") != args.run_id):
                    raise ValueError(
                        f"normalized security batch {batch_run_id} exists with different lineage"
                    )
                manifest_path = Path(existing["manifest_path"])
                normalized_reused = True
            else:
                target = (
                    args.data_root / "normalized" / "security_master"
                    / args.run_id / f"batch-{index:04d}.parquet"
                )
                manifest, manifest_path = publish_security_dataset(
                    table, path=target, data_root=args.data_root,
                    manifest_root=args.manifest_root, catalog=catalog,
                    source_id="tqcenter", run_id=batch_run_id,
                    dataset_version="1.0.0",
                    schema_registry_version=schema_registry["schema_registry_version"],
                    code_version=args.code_version, quality_report=quality_report,
                    parent_manifest_ids=(raw_result.manifest_id,),
                    parameters={
                        "snapshot_id": args.run_id,
                        "batch_index": index,
                        "batch_count": len(chunks),
                        "requested_security_codes": list(batch_codes),
                    },
                )
                normalized_reused = False

            batch_results.append({
                "batch_index": index,
                "requested_security_count": len(batch_codes),
                "normalized_row_count": table.num_rows,
                "raw_manifest_id": raw_result.manifest_id,
                "normalized_manifest_id": manifest.manifest_id,
                "normalized_reused": normalized_reused,
                "quality_passed": quality_report.passed,
                "manifest_path": str(manifest_path),
            })

    result = {
        "status": "completed",
        "source": "tqcenter",
        "snapshot_id": args.run_id,
        "requested_security_count": len(codes),
        "universe_discovery": "tqcenter_market_50_plus_53" if args.all_a_shares else "explicit_codes",
        "universe_raw_manifest_id": universe_raw_manifest_id,
        "batch_size": _BATCH_SIZE,
        "batch_count": len(chunks),
        "batches": batch_results,
        "live_scope": ("TQCenter market='50' SH/SZ plus market='53' BSE A-share stock universe only"
                       if args.all_a_shares else "only explicitly supplied security codes"),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
