"""Local full-scope daily-bars collection with RAW and NORMALIZED publication.

This is a local production entry point, not a CI smoke. It has no one-symbol
or 10-day cap; callers should batch requests according to provider limits.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ashare_data.calendar import optional_date
from ashare_data.collection.daily_bars import (
    akshare_collector,
    baostock_collector,
    fetch_akshare_daily_bars,
    fetch_baostock_daily_bars,
    fetch_tqcenter_daily_bars,
    raw_akshare_collector,
    raw_baostock_collector,
    raw_tqcenter_collector,
)
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.market_data import normalize_stock_daily
from ashare_data.metadata import MetadataCatalog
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


def _source_config(args):
    if args.source == "baostock":
        return (
            raw_baostock_collector(),
            {"trade_date": "date", "open": "open", "high": "high", "low": "low",
             "close": "close", "volume": "volume", "turnover": "amount"},
            "share", "CNY",
        )
    if args.source == "akshare":
        return (
            raw_akshare_collector(),
            {"trade_date": "日期", "open": "开盘", "high": "最高", "low": "最低",
             "close": "收盘", "volume": "成交量", "turnover": "成交额"},
            "lot", "CNY",
        )
    if args.tqcenter_callable and (not args.tqcenter_volume_unit or not args.tqcenter_turnover_unit):
        raise ValueError("TQCenter requires explicit volume and turnover units confirmed for the installed client")
    if args.tqcenter_callable:
        if not args.tqcenter_columns:
            raise ValueError("custom TQCenter callable requires --tqcenter-columns JSON mapping")
        columns = _parse_columns(args.tqcenter_columns)
        fetch_one = _load_callable(args.tqcenter_callable)
        provider = raw_tqcenter_collector(fetch_one, date_column=columns["trade_date"])
    else:
        columns = {
            "trade_date": "trade_date", "open": "open", "high": "high",
            "low": "low", "close": "close", "volume": "volume",
            "turnover": "turnover",
        }
        fetch_one = lambda code, start, end: fetch_tqcenter_daily_bars(
            code, start, end, initialize_path=args.tqcenter_initialize_path,
        )
        provider = raw_tqcenter_collector(fetch_one, date_column="trade_date")
    return provider, columns, args.tqcenter_volume_unit or "share", args.tqcenter_turnover_unit or "10k_CNY"


def _parse_security_codes(inline: str | None, file_path: str | None) -> tuple[str, ...]:
    """Load a deterministic security universe from CLI text or a UTF-8 file.

    Files accept one code per line or comma-separated codes; blank lines and
    trailing # comments are ignored. Duplicate codes are rejected rather than
    silently causing duplicate provider calls or duplicate daily bars.
    """
    if bool(inline) == bool(file_path):
        raise ValueError("provide exactly one of --security-codes or --security-codes-file")
    if file_path:
        content = Path(file_path).read_text(encoding="utf-8-sig")
        tokens = []
        for line in content.splitlines():
            tokens.extend(line.split("#", 1)[0].replace(",", " ").split())
    else:
        tokens = [item.strip() for item in inline.split(",") if item.strip()]
    codes = tuple(item.strip().upper() for item in tokens if item.strip())
    if not codes:
        raise ValueError("security-code input contains no securities")
    if len(codes) != len(set(codes)):
        raise ValueError("security-code input contains duplicate securities")
    return codes


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect unadjusted daily bars locally; publish RAW and NORMALIZED Parquet."
    )
    parser.add_argument("--source", choices=("baostock", "akshare", "tqcenter"), default="tqcenter")
    parser.add_argument("--security-codes", help="Comma-separated CODE.SH/CODE.SZ/CODE.BJ")
    parser.add_argument("--security-codes-file", help="UTF-8 file: one code per line or comma-separated; # comments supported")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional normalized-row safety cap; omitted for full local collection")
    parser.add_argument("--tqcenter-callable",
                        help="Optional custom module.path:callable; native Windows client is used by default")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--tqcenter-columns",
                        help='Required only with a custom callable; JSON map of provider columns')
    parser.add_argument("--tqcenter-volume-unit", choices=("share", "lot"),
                        help="Native TQCenter defaults to share; required for a custom callable")
    parser.add_argument("--tqcenter-turnover-unit", choices=("CNY", "10k_CNY"),
                        help="Native TQCenter defaults to 10k_CNY; required for a custom callable")
    args = parser.parse_args()

    try:
        codes = _parse_security_codes(args.security_codes, args.security_codes_file)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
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
    collector, columns, volume_unit, turnover_unit = _source_config(args)
    registry = CollectorRegistry()
    registry.register(collector)

    data_root = Path(args.data_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()
    raw_root = data_root / "raw"
    collected_at = datetime.now(timezone.utc)

    with MetadataCatalog(catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root,
            manifest_root=manifest_root,
            catalog=catalog,
            collectors=registry,
            code_version=args.code_version,
        )
        raw_result = engine.run(request)

        raw_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
        with raw_result.raw_file.open("r", encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    record = json.loads(line)
                    raw_by_code[record["security_code"]].append(record)

        normalized = []
        for code in codes:
            source_rows = raw_by_code.get(code, [])
            if not source_rows:
                raise ValueError(f"RAW collection has no rows for requested security {code}")
            normalized.extend(normalize_stock_daily(
                source_rows,
                security=code,
                source=args.source,
                collected_at=collected_at,
                start_date=start,
                end_date=end,
                columns=columns,
                volume_unit=volume_unit,
                turnover_unit=turnover_unit,
                adjustment="none",
            ))

        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml",
            ROOT / "configs/quality/rules.yaml",
        )
        table, report = build_dataset_table(
            normalized,
            dataset_name="stock_daily",
            registry_path=ROOT / "configs/schemas/registry.yaml",
            validator=validator,
            run_id=args.run_id,
            max_rows=args.max_rows,
            expected_start_date=start,
            expected_end_date=end,
        )
        relative_path = Path("normalized/market/stock_daily") / args.source / f"{args.run_id}.parquet"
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
            parent_manifest_ids=(raw_result.manifest_id,),
            min_date=min(row["trade_date"] for row in normalized),
            max_date=max(row["trade_date"] for row in normalized),
            parameters={
                **dict(request.parameters),
                "security_codes": list(codes),
                "security_code_count": len(codes),
                "security_code_input": "file" if args.security_codes_file else "inline",
                "requested_start_date": start.isoformat(),
                "requested_end_date": end.isoformat(),
                "raw_manifest_id": raw_result.manifest_id,
                "max_rows": args.max_rows,
            },
        )
        registered = catalog.list_manifests("stock_daily")
        if not any(item["manifest_id"] == manifest.manifest_id for item in registered):
            raise RuntimeError("published stock_daily manifest was not registered in DuckDB")

    print(json.dumps({
        "source": args.source,
        "security_count": len(codes),
        "raw_row_count": raw_result.row_count,
        "normalized_row_count": table.num_rows,
        "min_date": min(row["trade_date"] for row in normalized).isoformat(),
        "max_date": max(row["trade_date"] for row in normalized).isoformat(),
        "adjustment": "none",
        "quality_passed": report.passed,
        "raw_manifest_id": raw_result.manifest_id,
        "normalized_manifest_id": manifest.manifest_id,
        "normalized_manifest_path": str(manifest_path),
        "catalog_path": str(catalog_path),
    }, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("quality validation failed")


if __name__ == "__main__":
    main()
