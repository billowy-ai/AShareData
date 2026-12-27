"""Collect a bounded current concept-board master into RAW and NORMALIZED layers."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from ashare_data.collection.concepts import fetch_akshare_concept_names, normalize_akshare_concept_master, normalize_concept_master
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import BaseCollector, CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]


def _callable(spec):
    module_name, separator, attribute = spec.partition(":")
    if not separator:
        raise ValueError("callable must use module:function syntax")
    value = getattr(importlib.import_module(module_name), attribute)
    if not callable(value):
        raise TypeError(f"configured object is not callable: {spec}")
    return value


class RawConceptMasterCollector(BaseCollector):
    dataset_name = "concept_master"

    def __init__(self, source_id, fetch_all):
        self.source_id, self.fetch_all = source_id, fetch_all

    def collect(self, request):
        rows = list(self.fetch_all())
        limit = int(request.parameters["max_rows"])
        if not rows:
            raise ValueError("provider returned an empty concept master")
        if len(rows) > limit:
            raise ValueError(f"concept master exceeds max_rows={limit}")
        yield from rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("akshare", "tqcenter"), required=True)
    parser.add_argument("--taxonomy", required=True)
    parser.add_argument("--taxonomy-version", required=True)
    parser.add_argument("--tqcenter-callable", help="TQCenter module:function returning current concept rows")
    parser.add_argument("--code-column", default="concept_code")
    parser.add_argument("--name-column", default="concept_name")
    parser.add_argument("--max-rows", type=int, default=20_000)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()
    if args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")
    if args.source == "akshare":
        if args.taxonomy != "eastmoney_concept" or args.taxonomy_version != "provider_current":
            raise SystemExit("AKShare current master must use eastmoney_concept/provider_current")
        fetch_all = fetch_akshare_concept_names
    else:
        if not args.tqcenter_callable:
            raise SystemExit("TQCenter requires --tqcenter-callable")
        fetch_all = _callable(args.tqcenter_callable)

    collector = RawConceptMasterCollector(args.source, fetch_all)
    collectors = CollectorRegistry()
    collectors.register(collector)
    data_root, raw_root = Path(args.data_root).resolve(), Path(args.raw_root).resolve()
    manifest_root, catalog_path = Path(args.manifest_root).resolve(), Path(args.catalog_path).resolve()
    request = CollectionRequest(
        source_id=args.source, dataset_name="concept_master", run_id=args.run_id,
        parameters={"max_rows": args.max_rows},
    )
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=collectors, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"], max_retries=0,
        )
        raw_result = engine.run(request)
        raw_rows = [json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        collected_at = datetime.now(timezone.utc)
        if args.source == "akshare":
            normalized = normalize_akshare_concept_master(raw_rows, collected_at=collected_at)
        else:
            normalized = normalize_concept_master(
                [{"concept_code": row.get(args.code_column),
                  "concept_name": row.get(args.name_column),
                  "source_record_id": row.get("source_record_id")}
                 for row in raw_rows],
                taxonomy=args.taxonomy, taxonomy_version=args.taxonomy_version,
                source=args.source, collected_at=collected_at, max_rows=args.max_rows,
            )
        validator = QualityValidator(ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml")
        table, report = build_dataset_table(
            normalized, dataset_name="concept_master",
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator, run_id=args.run_id, max_rows=args.max_rows,
        )
        existing = [item for item in catalog.list_manifests("concept_master")
                    if item["run_id"] == args.run_id]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != args.source or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different concept master")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published concept master failed integrity check: {item.path}")
            print(json.dumps({"row_count": old.row_count, "manifest_id": old.manifest_id,
                              "raw_manifest_id": raw_result.manifest_id, "reused": True}, indent=2))
            return
        manifest, manifest_path = publish_dataset(
            table, dataset_name="concept_master",
            path=data_root / "normalized" / "concept_master" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=[raw_result.manifest_id],
            parameters={"taxonomy": args.taxonomy, "taxonomy_version": args.taxonomy_version,
                        "max_rows": args.max_rows},
        )
        print(json.dumps({"row_count": table.num_rows, "manifest_id": manifest.manifest_id,
                          "manifest_path": str(manifest_path), "raw_manifest_id": raw_result.manifest_id,
                          "raw_rows": raw_result.row_count, "reused": False}, indent=2))


if __name__ == "__main__":
    main()
