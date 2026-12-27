"""Collect one industry taxonomy or a bounded industry-index daily range."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.industry import (
    IndustryDailyCollector, IndustryMasterCollector,
    fetch_akshare_industry_daily, fetch_akshare_industry_master,
    normalize_industry_daily, normalize_industry_master,
)
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]


def _load_callable(spec: str):
    module_name, separator, attribute = spec.partition(":")
    if not separator:
        raise ValueError("callable must use module:function syntax")
    value: Any = getattr(importlib.import_module(module_name), attribute)
    if not callable(value):
        raise TypeError(f"configured object is not callable: {spec}")
    return value


def _json_object(value: str | None, *, required: bool = False) -> dict[str, str]:
    if not value:
        if required:
            raise ValueError("a JSON object is required")
        return {}
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or not parsed or any(
        not isinstance(key, str) or not isinstance(item, str) or not item
        for key, item in parsed.items()
    ):
        raise ValueError("expected a non-empty JSON object with string values")
    return parsed


def _build_collector(args, codes: list[str]):
    if args.dataset == "industry_master":
        if args.source == "akshare":
            return IndustryMasterCollector(
                "akshare", fetch_akshare_industry_master,
                classification_system=args.classification_system,
                classification_version=args.classification_version,
                columns={"industry_code": "板块代码", "industry_name": "板块名称"},
            )
        if not args.tqcenter_master_callable:
            raise ValueError("TQCenter master collection requires --tqcenter-master-callable")
        return IndustryMasterCollector(
            "tqcenter", _load_callable(args.tqcenter_master_callable),
            classification_system=args.classification_system,
            classification_version=args.classification_version,
            columns=_json_object(args.master_columns, required=True),
        )

    if args.source == "akshare":
        if not args.industry_names:
            raise ValueError("AKShare daily collection requires --industry-names JSON code-to-name mapping")
        names = _json_object(args.industry_names, required=True)
        missing = sorted(set(codes) - set(names))
        if missing:
            raise ValueError(f"industry names missing for codes: {missing}")
        return IndustryDailyCollector(
            "akshare", lambda code, start, end: fetch_akshare_industry_daily(names[code], start, end),
            classification_system=args.classification_system,
            classification_version=args.classification_version,
            columns={"trade_date": "日期", "open": "开盘", "high": "最高",
                     "low": "最低", "close": "收盘", "volume": "成交量", "turnover": "成交额"},
            volume_unit="lot", turnover_unit="CNY",
        )
    if not args.tqcenter_daily_callable:
        raise ValueError("TQCenter daily collection requires --tqcenter-daily-callable")
    if not args.volume_unit or not args.turnover_unit:
        raise ValueError("TQCenter requires explicit --volume-unit and --turnover-unit")
    return IndustryDailyCollector(
        "tqcenter", _load_callable(args.tqcenter_daily_callable),
        classification_system=args.classification_system,
        classification_version=args.classification_version,
        columns=_json_object(args.daily_columns, required=True),
        volume_unit=args.volume_unit, turnover_unit=args.turnover_unit,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=("industry_master", "industry_daily"), required=True)
    parser.add_argument("--source", choices=("akshare", "tqcenter"), required=True)
    parser.add_argument("--classification-system", required=True)
    parser.add_argument("--classification-version", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--industry-codes", help="Comma-separated industry codes for daily collection")
    parser.add_argument("--industry-names", help="JSON mapping industry code to AKShare board name")
    parser.add_argument("--start-date", help="Inclusive YYYY-MM-DD; required for industry_daily")
    parser.add_argument("--end-date", help="Inclusive YYYY-MM-DD; required for industry_daily")
    parser.add_argument("--max-rows", type=int, default=10000)
    parser.add_argument("--tqcenter-master-callable")
    parser.add_argument("--master-columns")
    parser.add_argument("--tqcenter-daily-callable")
    parser.add_argument("--daily-columns")
    parser.add_argument("--volume-unit", choices=("share", "lot"))
    parser.add_argument("--turnover-unit", choices=("CNY", "10k_CNY"))
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    if args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")
    codes = []
    start = end = None
    if args.dataset == "industry_daily":
        if not args.industry_codes or not args.start_date or not args.end_date:
            raise SystemExit("industry_daily requires --industry-codes, --start-date and --end-date")
        codes = [item.strip() for item in args.industry_codes.split(",") if item.strip()]
        if not codes or len(set(codes)) != len(codes):
            raise SystemExit("--industry-codes must be non-empty and unique")
        start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
        if start > end:
            raise SystemExit("--start-date cannot be later than --end-date")

    collector = _build_collector(args, codes)
    registry = CollectorRegistry()
    registry.register(collector)
    data_root = Path(args.data_root).resolve()
    raw_root = Path(args.raw_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()

    request = CollectionRequest(
        source_id=args.source, dataset_name=args.dataset, run_id=args.run_id,
        start_date=start, end_date=end, parameters={
            "industry_codes": codes, "max_rows": args.max_rows,
            "classification_system": args.classification_system,
            "classification_version": args.classification_version,
        },
    )
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"],
            max_retries=0,
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        collected_at = datetime.now(timezone.utc)
        if args.dataset == "industry_master":
            normalized = normalize_industry_master(
                raw_rows, classification_system=args.classification_system,
                classification_version=args.classification_version, source=args.source,
                collected_at=collected_at, columns=collector.columns, max_rows=args.max_rows,
            )
            min_date = max_date = None
        else:
            normalized = []
            for code in codes:
                selected = [row for row in raw_rows if row.get("industry_code") == code]
                normalized.extend(normalize_industry_daily(
                    selected, classification_system=args.classification_system,
                    classification_version=args.classification_version, industry_code=code,
                    source=args.source, start_date=start, end_date=end,
                    collected_at=collected_at, columns=collector.columns,
                    volume_unit=collector.volume_unit, turnover_unit=collector.turnover_unit,
                    max_rows=args.max_rows,
                ))
            min_date, max_date = start, end

        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
        )
        table, report = build_dataset_table(
            normalized, dataset_name=args.dataset,
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator, run_id=args.run_id,
            expected_start_date=min_date, expected_end_date=max_date,
        )
        existing = [
            item for item in catalog.list_manifests(args.dataset)
            if item["run_id"] == args.run_id
        ]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != args.source or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different industry-data request")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published industry file failed integrity check: {item.path}")
            print(json.dumps({
                "row_count": old.row_count, "manifest_id": old.manifest_id,
                "raw_manifest_id": raw_result.manifest_id, "reused": True,
            }, ensure_ascii=False, indent=2))
            return

        manifest, manifest_path = publish_dataset(
            table, dataset_name=args.dataset,
            path=data_root / "normalized" / args.dataset / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=[raw_result.manifest_id],
            min_date=min_date, max_date=max_date,
            parameters={
                "classification_system": args.classification_system,
                "classification_version": args.classification_version,
                "industry_codes": codes,
                "max_rows": args.max_rows,
            },
        )
        print(json.dumps({
            "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
            "manifest_path": str(manifest_path), "raw_manifest_id": raw_result.manifest_id,
            "raw_rows": raw_result.row_count, "reused": False,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
