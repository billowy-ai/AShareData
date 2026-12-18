"""Local full-scope daily-bars collection and NORMALIZED publication.

Unlike the CI smoke script, this command has no one-symbol or 10-day test cap.
Callers should batch securities and date ranges according to provider limits.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping

from ashare_data.collection.daily_bars import (
    akshare_collector,
    baostock_collector,
    tqcenter_collector,
)
from ashare_data.collection.protocol import CollectionRequest
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]


def _load_callable(spec: str) -> Callable[..., Any]:
    if ":" not in spec:
        raise ValueError("callable must use module.path:attribute format")
    module_name, attribute = spec.split(":", 1)
    if not module_name or not attribute:
        raise ValueError("callable must use module.path:attribute format")
    value: Any = importlib.import_module(module_name)
    for part in attribute.split("."):
        value = getattr(value, part)
    if not callable(value):
        raise TypeError(f"{spec} is not callable")
    return value


def _parse_columns(value: str) -> Mapping[str, str]:
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("tqcenter-columns must be a non-empty JSON object")
    if any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in parsed.items()):
        raise ValueError("tqcenter-columns must map non-empty strings to strings")
    required = {"trade_date", "open", "high", "low", "close", "volume", "turnover"}
    if not required.issubset(parsed):
        raise ValueError(f"tqcenter-columns missing keys: {sorted(required - set(parsed))}")
    return parsed


def _build_collector(args):
    if args.source == "baostock":
        return baostock_collector()
    if args.source == "akshare":
        return akshare_collector()
    if not args.tqcenter_callable:
        raise ValueError("TQCenter requires --tqcenter-callable module.path:attribute")
    if not args.tqcenter_columns:
        raise ValueError("TQCenter requires --tqcenter-columns JSON mapping")
    return tqcenter_collector(
        _load_callable(args.tqcenter_callable),
        columns=_parse_columns(args.tqcenter_columns),
        volume_unit=args.tqcenter_volume_unit,
        turnover_unit=args.tqcenter_turnover_unit,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect unadjusted daily bars locally and publish Parquet/Manifest/DuckDB."
    )
    parser.add_argument("--source", choices=("baostock", "akshare", "tqcenter"), required=True)
    parser.add_argument("--security-codes", required=True, help="Comma-separated CODE.SH/CODE.SZ/CODE.BJ")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional operator safety cap; omitted for full local collection")
    parser.add_argument("--tqcenter-callable")
    parser.add_argument("--tqcenter-columns",
                        help='JSON map, e.g. {"trade_date":"date","open":"open",...}')
    parser.add_argument("--tqcenter-volume-unit", choices=("share", "lot"), default="share")
    parser.add_argument("--tqcenter-turnover-unit", choices=("CNY", "10k_CNY"), default="CNY")
    args = parser.parse_args()

    codes = tuple(code.strip().upper() for code in args.security_codes.split(",") if code.strip())
    if not codes:
        raise SystemExit("--security-codes must contain at least one code")
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.max_rows is not None and args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")

    request = CollectionRequest(
        source_id=args.source,
        dataset_name="stock_daily",
        run_id=args.run_id,
        start_date=start,
        end_date=end,
        security_codes=codes,
        parameters={"adjustment": "none", "collection_mode": "local"},
    )
    collector = _build_collector(args)
    rows = collector.collect(request)
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml",
        ROOT / "configs/quality/rules.yaml",
    )
    table, report = build_dataset_table(
        rows,
        dataset_name="stock_daily",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator,
        run_id=args.run_id,
        max_rows=args.max_rows,
        expected_start_date=start,
        expected_end_date=end,
    )

    data_root = Path(args.data_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()
    relative_path = Path("normalized/market/stock_daily") / args.source / f"{args.run_id}.parquet"
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        manifest, manifest_path = publish_dataset(
            table,
            dataset_name="stock_daily",
            path=data_root / relative_path,
            data_root=data_root,
            manifest_root=manifest_root,
            catalog=catalog,
            source_id=args.source,
            run_id=args.run_id,
            dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version,
            quality_report=report,
            min_date=min(row["trade_date"] for row in rows),
            max_date=max(row["trade_date"] for row in rows),
            parameters={
                **dict(request.parameters),
                "security_codes": list(codes),
                "requested_start_date": start.isoformat(),
                "requested_end_date": end.isoformat(),
                "max_rows": args.max_rows,
            },
        )
        registered = catalog.list_manifests("stock_daily")
        if not any(item["manifest_id"] == manifest.manifest_id for item in registered):
            raise RuntimeError("published stock_daily manifest was not registered in DuckDB")

    print(json.dumps({
        "source": args.source,
        "security_count": len(codes),
        "row_count": table.num_rows,
        "min_date": min(row["trade_date"] for row in rows).isoformat(),
        "max_date": max(row["trade_date"] for row in rows).isoformat(),
        "adjustment": "none",
        "quality_passed": report.passed,
        "parquet_path": str(data_root / relative_path),
        "manifest_path": str(manifest_path),
        "manifest_id": manifest.manifest_id,
        "catalog_path": str(catalog_path),
    }, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("quality validation failed")


if __name__ == "__main__":
    main()
