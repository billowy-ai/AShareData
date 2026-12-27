#!/usr/bin/env python3
"""Publish reviewed suspension/resumption events bound to source evidence Manifests."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.metadata import MetadataCatalog, read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.security_pipeline import (
    build_trading_status_event_table, publish_trading_status_event_dataset,
)
from ashare_data.trading_status_pipeline import bind_trading_status_events_to_evidence

ROOT = Path(__file__).resolve().parents[1]


def _load_approved(path: Path):
    text = path.read_text(encoding="utf-8")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(payload, dict):
        events = payload.get("normalized_events")
        if events is None:
            events = payload.get("approved_events")
        if not isinstance(events, list):
            raise ValueError("approved JSON package requires normalized_events or approved_events")
        return events
    if isinstance(payload, list):
        return payload
    raise ValueError("approved event input must be JSONL, a JSON array, or a review package")


def _load_parent_rows(catalog, data_root: Path, raw_root: Path, dataset: str, manifest_ids):
    registered = {
        item["manifest_id"]: item for item in catalog.list_manifests(dataset)
    }
    evidence = {}
    for manifest_id in manifest_ids:
        manifest = registered.get(manifest_id)
        if manifest is None:
            raise ValueError(f"parent manifest is not registered under {dataset}: {manifest_id}")
        source = manifest.get("source_id")
        if not isinstance(source, str) or not source:
            raise ValueError(f"parent manifest has no source_id: {manifest_id}")
        rows = evidence.setdefault(source, [])
        parent_manifest = read_manifest(Path(manifest["manifest_path"]))
        manifest_root = raw_root if parent_manifest.layer == "RAW" else data_root
        for item in catalog.list_files(manifest_id):
            path = manifest_root / item["file_path"]
            if not path.is_file():
                raise FileNotFoundError(path)
            suffix = path.suffix.lower()
            if suffix == ".parquet":
                rows.extend(pq.read_table(path).to_pylist())
            elif suffix in {".jsonl", ".ndjson"}:
                rows.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            elif suffix == ".json":
                payload = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(payload, list):
                    rows.extend(payload)
                elif isinstance(payload, dict):
                    rows.append(payload)
                else:
                    raise ValueError(f"unsupported JSON evidence payload: {path}")
    if not evidence:
        raise ValueError("parent manifests contain no source evidence rows")
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True,
                        help="Approved JSONL or CNINFO review package containing normalized_events")
    parser.add_argument("--parent-dataset", required=True,
                        help="Dataset name containing the source evidence records")
    parser.add_argument("--parent-manifest", action="append", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--max-rows", type=int, default=1000000)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    if args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")
    approved = _load_approved(args.input)
    if len(approved) > args.max_rows:
        raise SystemExit("--input exceeds --max-rows")

    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs" / "sources" / "registry.yaml"))
        evidence = _load_parent_rows(
            catalog, args.data_root, args.raw_root, args.parent_dataset, args.parent_manifest,
        )
        bound = bind_trading_status_events_to_evidence(approved, evidence)
        registry_path = ROOT / "configs" / "schemas" / "registry.yaml"
        validator = QualityValidator(
            registry_path, ROOT / "configs" / "quality" / "rules.yaml",
        )
        table, report = build_trading_status_event_table(
            bound, registry_path=registry_path, validator=validator,
            run_id=args.run_id, max_rows=args.max_rows,
        )
        manifest, manifest_path = publish_trading_status_event_dataset(
            table,
            path=args.data_root / "normalized" / "events" / "trading_status_events" / f"{args.run_id}.parquet",
            data_root=args.data_root, manifest_root=args.manifest_root,
            catalog=catalog, run_id=args.run_id, schema_registry_path=registry_path,
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=args.parent_manifest,
            parameters={
                "parent_dataset": args.parent_dataset,
                "approved_input": args.input.name,
                "approved_event_count": len(bound),
                "source_ids": sorted(evidence),
                "provider_coverage_claimed": False,
                "evidence_mode": "human_reviewed_source_records",
            },
        )
    print(json.dumps({
        "status": "completed", "dataset": "trading_status_events",
        "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
        "manifest_path": str(manifest_path),
        "parent_manifest_ids": args.parent_manifest,
        "source_ids": sorted(evidence),
        "quality_passed": report.passed,
        "provider_coverage_claimed": False,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
