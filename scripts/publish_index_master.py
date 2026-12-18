"""Publish the curated CN index registry as a versioned index_master dataset."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]


def load_index_master(path: str | Path, *, collected_at: datetime) -> list[dict[str, Any]]:
    registry_path = Path(path)
    raw_content = registry_path.read_bytes()
    registry = yaml.safe_load(raw_content)
    if not isinstance(registry, dict) or registry.get("market") != "CN":
        raise ValueError("index registry must declare market: CN")
    version = registry.get("index_registry_version")
    indexes = registry.get("indexes")
    if not isinstance(version, str) or not version.strip() or not isinstance(indexes, list) or not indexes:
        raise ValueError("index registry version and non-empty indexes are required")
    rows = []
    seen = set()
    for item in indexes:
        if not isinstance(item, dict):
            raise ValueError("index registry entries must be mappings")
        code = item.get("index_code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
            raise ValueError(f"invalid index code: {code!r}")
        if code in seen:
            raise ValueError(f"duplicate index code: {code}")
        seen.add(code)
        if item.get("exchange") != code.rsplit(".", 1)[1]:
            raise ValueError(f"index exchange does not match canonical code: {code}")
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError(f"index name is required: {code}")
        if not isinstance(item.get("category"), str) or not item["category"].strip():
            raise ValueError(f"index category is required: {code}")
        if item.get("priority") not in {"P0", "P1"}:
            raise ValueError(f"index priority is invalid: {code}")
        providers = item.get("provider_symbols") or {}
        if not isinstance(providers, dict):
            raise ValueError(f"provider_symbols must be a mapping: {code}")
        rows.append({
            "index_code":code, "name":item["name"], "market":"CN",
            "exchange":item["exchange"], "category":item["category"],
            "priority":item["priority"],
            "baostock_symbol":providers.get("baostock"),
            "akshare_symbol":providers.get("akshare"),
            "tqcenter_symbol":providers.get("tqcenter"),
            "index_registry_version":version,
            "collected_at":collected_at.astimezone(timezone.utc),
        })
    return rows


def _registry_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish the curated CN index master registry to Parquet and DuckDB.")
    parser.add_argument("--registry", default=str(ROOT / "configs/indexes/cn_important.yaml"))
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    collected_at = datetime.now(timezone.utc)
    rows = load_index_master(args.registry, collected_at=collected_at)
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
    )
    table, report = build_dataset_table(
        rows, dataset_name="index_master",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id=args.run_id,
    )
    data_root, manifest_root = Path(args.data_root).resolve(), Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        existing = [item for item in catalog.list_manifests("index_master") if item["run_id"] == args.run_id]
        if existing:
            if len(existing) != 1:
                raise RuntimeError(f"multiple index_master manifests found for run_id={args.run_id}")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id is not None or old.code_version != args.code_version
                    or old.parameters.get("index_registry_version") != rows[0]["index_registry_version"]
                    or old.parameters.get("registry_sha256") != _registry_sha256(args.registry)):
                raise ValueError("run_id already exists for a different index registry version/content")
            if old.quality_status != "passed":
                raise RuntimeError("existing index_master manifest is not quality-passed")
            for item in old.files:
                actual = file_record(
                    data_root / item.path, root=data_root, row_count=item.row_count,
                    schema_fingerprint=item.schema_fingerprint,
                )
                if actual != item:
                    raise RuntimeError(f"existing index_master file failed integrity check: {item.path}")
            print(json.dumps({
                "index_count":old.row_count,"quality_passed":True,
                "index_registry_version":rows[0]["index_registry_version"],
                "manifest_id":old.manifest_id,"manifest_path":existing[0]["manifest_path"],
                "catalog_path":str(catalog_path),"reused":True,
            },ensure_ascii=False,indent=2))
            return
        manifest, manifest_path = publish_dataset(
            table, dataset_name="index_master",
            path=data_root / "normalized/reference/index_master" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=None, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parameters={"registry_path":str(Path(args.registry).resolve()),
                        "index_registry_version":rows[0]["index_registry_version"],
                        "registry_sha256":_registry_sha256(args.registry)},
        )
        if not any(item["manifest_id"] == manifest.manifest_id for item in catalog.list_manifests("index_master")):
            raise RuntimeError("index_master manifest was not registered in DuckDB")
    print(json.dumps({
        "index_count":table.num_rows,"quality_passed":report.passed,
        "index_registry_version":rows[0]["index_registry_version"],
        "manifest_id":manifest.manifest_id,"manifest_path":str(manifest_path),
        "catalog_path":str(catalog_path),"reused":False,
    },ensure_ascii=False,indent=2))
    if not report.passed:
        raise SystemExit("index_master quality validation failed")


if __name__ == "__main__":
    main()
