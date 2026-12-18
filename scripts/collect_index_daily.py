"""Local full-scope index daily collection and immutable publication."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.index_daily import (
    akshare_index_collector, baostock_index_collector,
    raw_akshare_index_collector, raw_baostock_index_collector,
    raw_tqcenter_index_collector, tqcenter_index_collector,
)
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]


def _load_callable(spec: str) -> Callable[..., Any]:
    if ":" not in spec:
        raise ValueError("callable must use module.path:attribute format")
    module_name, attribute = spec.split(":", 1)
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
    required = {"trade_date", "open", "high", "low", "close", "volume", "turnover"}
    if not required.issubset(parsed) or any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in parsed.items()):
        raise ValueError(f"tqcenter-columns must map strings and include {sorted(required)}")
    return parsed


def _source_config(args):
    if args.source == "baostock":
        return raw_baostock_index_collector(), baostock_index_collector(), {
            "trade_date":"date","open":"open","high":"high","low":"low",
            "close":"close","volume":"volume","turnover":"amount",
        }, "share", "CNY"
    if args.source == "akshare":
        return raw_akshare_index_collector(), akshare_index_collector(), {
            "trade_date":"日期","open":"开盘","high":"最高","low":"最低",
            "close":"收盘","volume":"成交量","turnover":"成交额",
        }, "lot", "CNY"
    if not args.tqcenter_callable or not args.tqcenter_columns:
        raise ValueError("TQCenter requires --tqcenter-callable and --tqcenter-columns")
    columns = _parse_columns(args.tqcenter_columns)
    fetch_one = _load_callable(args.tqcenter_callable)
    return (
        raw_tqcenter_index_collector(fetch_one, date_column=columns["trade_date"]),
        tqcenter_index_collector(fetch_one, columns=columns,
            volume_unit=args.tqcenter_volume_unit, turnover_unit=args.tqcenter_turnover_unit),
        columns, args.tqcenter_volume_unit, args.tqcenter_turnover_unit,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect unadjusted index daily bars locally; publish RAW and NORMALIZED Parquet."
    )
    parser.add_argument("--source", choices=("baostock", "akshare", "tqcenter"), required=True)
    parser.add_argument("--index-codes", required=True, help="Comma-separated CODE.SH/CODE.SZ/CODE.BJ")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--max-rows", type=int, default=None)
    parser.add_argument("--tqcenter-callable")
    parser.add_argument("--tqcenter-columns")
    parser.add_argument("--tqcenter-volume-unit", choices=("share", "lot"), default="share")
    parser.add_argument("--tqcenter-turnover-unit", choices=("CNY", "10k_CNY"), default="CNY")
    args = parser.parse_args()

    codes = tuple(code.strip().upper() for code in args.index_codes.split(",") if code.strip())
    if not codes or len(set(codes)) != len(codes):
        raise SystemExit("--index-codes must contain unique index codes")
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.max_rows is not None and args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")

    request = CollectionRequest(
        source_id=args.source, dataset_name="index_daily", run_id=args.run_id,
        start_date=start, end_date=end, security_codes=codes,
        parameters={"adjustment":"none", "collection_mode":"local"},
    )
    raw_collector, normalizer_collector, columns, volume_unit, turnover_unit = _source_config(args)
    registry = CollectorRegistry()
    registry.register(raw_collector)

    data_root, manifest_root = Path(args.data_root).resolve(), Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()
    collected_at = datetime.now(timezone.utc)
    with MetadataCatalog(catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=data_root / "raw", manifest_root=manifest_root, catalog=catalog,
            collectors=registry, code_version=args.code_version,
        )
        raw_result = engine.run(request)
        raw_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
        with raw_result.raw_file.open("r", encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    record = json.loads(line)
                    raw_by_code[record["index_code"]].append(record)

        normalized = []
        for code in codes:
            source_rows = raw_by_code.get(code, [])
            if not source_rows:
                raise ValueError(f"RAW collection has no rows for requested index {code}")
            normalized.extend(normalizer_collector.collect(CollectionRequest(
                source_id=args.source, dataset_name="index_daily", run_id=args.run_id,
                start_date=start, end_date=end, security_codes=(code,),
                parameters={"collected_at":collected_at, "max_rows":args.max_rows},
            )) if args.source == "tqcenter" and False else [])
            from ashare_data.collection.index_daily import normalize_index_daily
            normalized.extend(normalize_index_daily(
                source_rows, index_code=code, source=args.source, collected_at=collected_at,
                start_date=start, end_date=end, columns=columns,
                volume_unit=volume_unit, turnover_unit=turnover_unit, adjustment="none",
                max_rows=args.max_rows,
            ))

        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
        )
        table, report = build_dataset_table(
            normalized, dataset_name="index_daily",
            registry_path=ROOT / "configs/schemas/registry.yaml", validator=validator,
            run_id=args.run_id, max_rows=None,
            expected_start_date=start, expected_end_date=end,
        )
        relative_path = Path("normalized/market/index_daily") / args.source / f"{args.run_id}.parquet"
        manifest, manifest_path = publish_dataset(
            table, dataset_name="index_daily", path=data_root / relative_path,
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id=args.source, run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=report,
            parent_manifest_ids=(raw_result.manifest_id,),
            min_date=min(row["trade_date"] for row in normalized),
            max_date=max(row["trade_date"] for row in normalized),
            parameters={
                **dict(request.parameters), "index_codes":list(codes),
                "requested_start_date":start.isoformat(), "requested_end_date":end.isoformat(),
                "raw_manifest_id":raw_result.manifest_id, "max_rows":args.max_rows,
            },
        )
        if not any(item["manifest_id"] == manifest.manifest_id for item in catalog.list_manifests("index_daily")):
            raise RuntimeError("published index_daily manifest was not registered in DuckDB")

    print(json.dumps({
        "source":args.source, "index_count":len(codes), "raw_row_count":raw_result.row_count,
        "normalized_row_count":table.num_rows,
        "min_date":min(row["trade_date"] for row in normalized).isoformat(),
        "max_date":max(row["trade_date"] for row in normalized).isoformat(),
        "adjustment":"none", "quality_passed":report.passed,
        "raw_manifest_id":raw_result.manifest_id,
        "normalized_manifest_id":manifest.manifest_id,
        "normalized_manifest_path":str(manifest_path), "catalog_path":str(catalog_path),
    }, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("quality validation failed")


if __name__ == "__main__":
    main()
