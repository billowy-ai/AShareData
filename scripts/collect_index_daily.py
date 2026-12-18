"""Local full-scope index daily collection and immutable publication."""
from __future__ import annotations

import argparse
import importlib
import hashlib
import json
import os
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.index_daily import (
    raw_akshare_index_collector, raw_baostock_index_collector,
    raw_tqcenter_index_collector, fetch_tqcenter_index_daily_bars,
)
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]


def _load_index_registry(path: str | Path) -> dict[str, Any]:
    registry_path = Path(path)
    raw_content = registry_path.read_bytes()
    data = yaml.safe_load(raw_content)
    if not isinstance(data, dict) or data.get("market") != "CN":
        raise ValueError("index registry must declare market: CN")
    if not isinstance(data.get("index_registry_version"), str) or not data["index_registry_version"].strip():
        raise ValueError("index registry version is required")
    indexes = data.get("indexes")
    if not isinstance(indexes, list) or not indexes:
        raise ValueError("index registry must contain a non-empty indexes list")
    seen = set()
    for item in indexes:
        if not isinstance(item, dict):
            raise ValueError("each index registry entry must be a mapping")
        code = item.get("index_code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
            raise ValueError(f"invalid canonical index_code: {code!r}")
        if code in seen:
            raise ValueError(f"duplicate index_code in registry: {code}")
        seen.add(code)
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError(f"index name is required: {code}")
        if item.get("exchange") != code.rsplit(".", 1)[1]:
            raise ValueError(f"index exchange does not match code: {code}")
        if item.get("priority") not in {"P0", "P1"}:
            raise ValueError(f"unsupported index priority: {code}")
        providers = item.get("provider_symbols")
        if not isinstance(providers, dict) or not providers:
            raise ValueError(f"provider symbol mappings are required: {code}")
        base, exchange = code.rsplit(".", 1)
        if providers.get("baostock") != f"{exchange.lower()}.{base}":
            raise ValueError(f"BaoStock symbol mapping does not match canonical code: {code}")
        if providers.get("akshare") != base:
            raise ValueError(f"AKShare symbol mapping does not match canonical code: {code}")
    data["_registry_sha256"] = hashlib.sha256(raw_content).hexdigest()
    return data


def _select_index_entries(registry: Mapping[str, Any], priority: str) -> list[dict[str, Any]]:
    if priority not in {"P0", "P1", "ALL"}:
        raise ValueError("priority must be P0, P1 or ALL")
    return [
        item for item in registry["indexes"]
        if priority == "ALL" or item["priority"] == priority
    ]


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
        return raw_baostock_index_collector(), {
            "trade_date":"date","open":"open","high":"high","low":"low",
            "close":"close","volume":"volume","turnover":"amount",
        }, "share", "CNY", "query_history_k_data_plus"
    if args.source == "akshare":
        import akshare as ak
        api_name = "index_zh_hist_em" if callable(getattr(ak, "index_zh_hist_em", None)) else "index_zh_a_hist"
        return raw_akshare_index_collector(), {
            "trade_date":"日期","open":"开盘","high":"最高","low":"最低",
            "close":"收盘","volume":"成交量","turnover":"成交额",
        }, "lot", "CNY", api_name
    if not args.tqcenter_volume_unit or not args.tqcenter_turnover_unit:
        raise ValueError("TQCenter requires explicit --tqcenter-volume-unit and --tqcenter-turnover-unit; do not assume units")
    if args.tqcenter_callable:
        if not args.tqcenter_columns:
            raise ValueError("custom TQCenter callable requires --tqcenter-columns")
        columns = _parse_columns(args.tqcenter_columns)
        fetch_one = _load_callable(args.tqcenter_callable)
        date_column = columns["trade_date"]
        provider_api = args.tqcenter_callable
    else:
        fetch_one = lambda code, start, end: fetch_tqcenter_index_daily_bars(
            code, start, end, initialize_path=args.tqcenter_initialize_path
        )
        columns = {
            "trade_date":"trade_date", "open":"open", "high":"high", "low":"low",
            "close":"close", "volume":"volume", "turnover":"turnover",
        }
        date_column = "trade_date"
        provider_api = "tq.get_market_data"
    return (
        raw_tqcenter_index_collector(fetch_one, date_column=date_column),
        columns, args.tqcenter_volume_unit, args.tqcenter_turnover_unit,
        provider_api,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect unadjusted index daily bars locally; publish RAW and NORMALIZED Parquet."
    )
    parser.add_argument("--source", choices=("baostock", "akshare", "tqcenter"), required=True)
    parser.add_argument("--index-codes", help="Optional comma-separated explicit CODE.SH/CODE.SZ/CODE.BJ list; overrides registry selection")
    parser.add_argument("--index-registry", default=str(ROOT / "configs/indexes/cn_important.yaml"))
    parser.add_argument("--priority", choices=("P0", "P1", "ALL"), default="P0", help="Registry selection when --index-codes is omitted")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--max-rows", type=int, default=None)
    parser.add_argument("--tqcenter-callable", help="Optional custom module:callable; default uses native Windows TQCenter")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()), help="Path passed to tq.initialize for the native client")
    parser.add_argument("--tqcenter-columns")
    parser.add_argument("--tqcenter-volume-unit", choices=("share", "lot"), help="Required for TQCenter because client/version unit semantics must be confirmed")
    parser.add_argument("--tqcenter-turnover-unit", choices=("CNY", "10k_CNY"), help="Required for TQCenter because client/version unit semantics must be confirmed")
    args = parser.parse_args()

    index_registry = _load_index_registry(args.index_registry)
    if args.index_codes:
        codes = tuple(code.strip().upper() for code in args.index_codes.split(",") if code.strip())
        if not codes or len(set(codes)) != len(codes):
            raise SystemExit("--index-codes must contain unique index codes")
        registry_entries = {item["index_code"]: item for item in index_registry["indexes"]}
        selected_entries = [registry_entries[code] for code in codes if code in registry_entries]
    else:
        selected_entries = _select_index_entries(index_registry, args.priority)
        codes = tuple(item["index_code"] for item in selected_entries)
        if not codes:
            raise SystemExit(f"index registry has no entries for priority {args.priority}")
    if any(not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code) for code in codes):
        raise SystemExit("index codes must use CODE.SH, CODE.SZ or CODE.BJ format")
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.max_rows is not None and args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")

    raw_collector, columns, volume_unit, turnover_unit, provider_api = _source_config(args)
    request = CollectionRequest(
        source_id=args.source, dataset_name="index_daily", run_id=args.run_id,
        start_date=start, end_date=end, security_codes=codes,
        parameters={
            "adjustment":"none", "collection_mode":"local",
            "provider_api":provider_api, "volume_unit":volume_unit,
            "turnover_unit":turnover_unit,
            "index_registry_version":index_registry["index_registry_version"],
            "index_registry_sha256":index_registry["_registry_sha256"],
            "index_names":{item["index_code"]:item["name"] for item in selected_entries},
        },
    )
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
        existing = [item for item in catalog.list_manifests("index_daily") if item["run_id"] == args.run_id]
        if existing:
            if len(existing) != 1:
                raise RuntimeError(f"multiple normalized index_daily manifests found for run_id={args.run_id}")
            existing_manifest = read_manifest(existing[0]["manifest_path"])
            expected_parameters = {
                "index_codes":list(codes),
                "requested_start_date":start.isoformat(),
                "requested_end_date":end.isoformat(),
                "index_registry_version":index_registry["index_registry_version"],
                "index_registry_sha256":index_registry["_registry_sha256"],
                "provider_api":provider_api,
                "volume_unit":volume_unit,
                "turnover_unit":turnover_unit,
                "max_rows":args.max_rows,
            }
            if (existing_manifest.source_id != args.source
                    or existing_manifest.parent_manifest_ids != (raw_result.manifest_id,)
                    or existing_manifest.code_version != args.code_version):
                raise ValueError("run_id already has an index_daily publication with different source, code version or RAW lineage")
            for key, value in expected_parameters.items():
                if existing_manifest.parameters.get(key) != value:
                    raise ValueError(f"run_id already has an index_daily publication with different {key}")
            if existing_manifest.quality_status != "passed" or not raw_result.raw_file.is_file():
                raise RuntimeError("existing index_daily publication or its RAW parent is incomplete")
            for file in existing_manifest.files:
                actual_path = data_root / file.path
                actual = file_record(
                    actual_path, root=data_root, row_count=file.row_count,
                    schema_fingerprint=file.schema_fingerprint,
                )
                if actual != file:
                    raise RuntimeError(f"existing index_daily publication file failed integrity check: {file.path}")
            print(json.dumps({
                "source":args.source, "index_count":len(codes),
                "raw_row_count":raw_result.row_count, "normalized_row_count":existing_manifest.row_count,
                "min_date":existing_manifest.min_date.isoformat() if existing_manifest.min_date else None,
                "max_date":existing_manifest.max_date.isoformat() if existing_manifest.max_date else None,
                "adjustment":"none", "quality_passed":True,
                "raw_manifest_id":raw_result.manifest_id,
                "normalized_manifest_id":existing_manifest.manifest_id,
                "normalized_manifest_path":existing[0]["manifest_path"],
                "catalog_path":str(catalog_path), "reused":True,
            }, ensure_ascii=False, indent=2))
            return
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
            run_id=args.run_id, max_rows=args.max_rows,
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
        "normalized_manifest_path":str(manifest_path), "catalog_path":str(catalog_path), "reused":False,
    }, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("quality validation failed")


if __name__ == "__main__":
    main()
