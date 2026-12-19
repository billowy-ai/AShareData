"""Run the local multi-source corporate-action collection and publication pipeline.

This is the production local entry point. It collects each configured provider
before reconciliation, preserves source observations in RAW, quarantines
conflicts, and publishes one canonical NORMALIZED snapshot.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ashare_data.corporate_actions_pipeline import CorporateActionReconciliationPipeline
from ashare_data.corporate_actions_mapping import publish_corporate_action_adjustment_factors
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry

ROOT = Path(__file__).resolve().parents[1]
_CODE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


def _load_callable(spec: str) -> Callable[..., Any]:
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError("TQCenter callable must use module.path:attribute syntax")
    value = getattr(importlib.import_module(module_name), attribute)
    if not callable(value):
        raise TypeError(f"{spec} does not resolve to a callable")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-codes", required=True,
                        help="Comma-separated codes, e.g. 600000.SH,000001.SZ")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--sources", default="akshare,baostock",
                        help="Comma-separated subset of akshare,baostock,tqcenter")
    parser.add_argument("--baostock-year-type", choices=("operate", "report"), default="operate")
    parser.add_argument("--tqcenter-callable",
                        help="Optional injected Windows wrapper as module.path:attribute")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--publish-adjustment-factors", action="store_true", help="Publish factors using previous closes from local stock_daily Parquet")
    parser.add_argument("--factor-calculation-version", default="1.0.0")
    parser.add_argument("--run-id")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    codes = tuple(dict.fromkeys(item.strip().upper() for item in args.security_codes.split(",") if item.strip()))
    if not codes or any(not _CODE.fullmatch(code) for code in codes):
        raise SystemExit("--security-codes must contain canonical NNNNNN.SH/SZ/BJ codes")
    start_date, end_date = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start_date > end_date:
        raise SystemExit("--start-date cannot be later than --end-date")
    requested_sources = tuple(dict.fromkeys(
        item.strip().lower() for item in args.sources.split(",") if item.strip()
    ))
    if not requested_sources or set(requested_sources) - {"akshare", "baostock", "tqcenter"}:
        raise SystemExit("--sources must be a non-empty subset of akshare,baostock,tqcenter")
    registry_path = ROOT / "configs" / "sources" / "registry.yaml"
    source_registry = load_source_registry(registry_path)
    priorities = {item["source_id"]: item["priority"] for item in source_registry["sources"]}
    tq_callable = _load_callable(args.tqcenter_callable) if args.tqcenter_callable else None
    adapters = CorporateActionReconciliationPipeline.default_adapters(
        baostock_year_type=args.baostock_year_type,
        tq_get_divid_factors=tq_callable,
        tq_include="tqcenter" in requested_sources,
        tq_initialize_path=args.tqcenter_initialize_path,
    )
    selected_adapters = {source: adapters[source] for source in requested_sources}
    run_id = args.run_id or datetime.now(timezone.utc).strftime("corporate-actions-%Y%m%dT%H%M%S%fZ")
    pipeline = CorporateActionReconciliationPipeline(source_priority=priorities)

    args.data_root.mkdir(parents=True, exist_ok=True)
    args.manifest_root.mkdir(parents=True, exist_ok=True)
    factor_result = None
    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(source_registry)
        result = pipeline.collect_and_publish(
            selected_adapters, codes,
            start_date=start_date, end_date=end_date,
            collected_at=datetime.now(timezone.utc), run_id=run_id,
            publish_options={
                "data_root": str(args.data_root),
                "manifest_root": str(args.manifest_root),
                "catalog": catalog,
                "schema_registry_path": str(ROOT / "configs" / "schemas" / "registry.yaml"),
                "quality_rules_path": str(ROOT / "configs" / "quality" / "rules.yaml"),
                "code_version": args.code_version,
            },
        )
        if args.publish_adjustment_factors:
            factor_result = publish_corporate_action_adjustment_factors(
                None, collected_at=datetime.now(timezone.utc),
                run_id=f"{run_id}-factors", data_root=str(args.data_root),
                manifest_root=str(args.manifest_root), catalog=catalog,
                schema_registry_path=str(ROOT / "configs" / "schemas" / "registry.yaml"),
                quality_rules_path=str(ROOT / "configs" / "quality" / "rules.yaml"),
                code_version=args.code_version,
                calculation_version=args.factor_calculation_version,
            )

    summary = {
        "status": result["status"],
        "run_id": run_id,
        "sources": list(requested_sources),
        "security_count": len(codes),
        "source_observation_count": result.get("source_observation_count", 0),
        "canonical_event_count": result.get("canonical_event_count", 0),
        "published_event_count": result.get("published_event_count", 0),
        "quarantined_conflict_count": result.get("quarantined_conflict_count", 0),
        "raw_manifest_ids": [
            item.manifest_id for item in result.get("raw_manifests", [])
        ],
        "normalized_manifest_id": getattr(result.get("normalized_manifest"), "manifest_id", None),
        "quarantine_manifest_id": getattr(result.get("quarantine_manifest"), "manifest_id", None),
        "adjustment_factor_status": factor_result.get("status") if factor_result else None,
        "adjustment_factor_count": factor_result.get("factor_count", 0) if factor_result else 0,
        "adjustment_factor_manifest_id": getattr(factor_result.get("manifest"), "manifest_id", None) if factor_result else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0 if result["status"] in {"canonical_published", "raw_and_reconciliation_only", "no_source_rows"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
