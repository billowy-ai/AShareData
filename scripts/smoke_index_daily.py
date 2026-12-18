"""Run a strictly bounded one-index BaoStock daily sample through publication."""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from ashare_data.collection.index_daily import baostock_index_collector
from ashare_data.collection.protocol import CollectionRequest
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch one index for at most 10 calendar days and validate temporary publication."
    )
    parser.add_argument("--index-code", default="000001.SH")
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    args = parser.parse_args()

    code = args.index_code.strip().upper()
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
        raise SystemExit("index-code must be exactly one code with .SH, .SZ or .BJ suffix")
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end or (end - start).days > 9:
        raise SystemExit("CI index smoke is limited to an inclusive range of at most 10 calendar days")

    request = CollectionRequest(
        "baostock", "index_daily",
        f"baostock-index-smoke-{code.replace('.', '-')}-{start:%Y%m%d}-{end:%Y%m%d}",
        start_date=start, end_date=end, security_codes=(code,),
        parameters={"adjustment":"none", "max_indexes":1, "max_calendar_days":10, "max_rows":10},
    )
    rows = baostock_index_collector().collect(request)
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
    )
    table, report = build_dataset_table(
        rows, dataset_name="index_daily",
        registry_path=ROOT / "configs/schemas/registry.yaml", validator=validator,
        run_id=request.run_id, max_rows=10,
        expected_start_date=start, expected_end_date=end,
    )
    with tempfile.TemporaryDirectory(prefix="ashare-baostock-index-daily-") as tmp:
        root = Path(tmp)
        data_root = root / "data"
        with MetadataCatalog(root / "catalog.duckdb") as catalog:
            catalog.register_source_registry(
                load_source_registry(ROOT / "configs/sources/registry.yaml")
            )
            manifest, _ = publish_dataset(
                table, dataset_name="index_daily",
                path=data_root / "normalized/market/index_daily/sample.parquet",
                data_root=data_root, manifest_root=root / "manifests", catalog=catalog,
                source_id="baostock", run_id=request.run_id, dataset_version="1.0.0",
                schema_registry_path=ROOT / "configs/schemas/registry.yaml",
                code_version=os.environ.get("GITHUB_SHA", "local"),
                quality_report=report,
                min_date=min(row["trade_date"] for row in rows),
                max_date=max(row["trade_date"] for row in rows),
                parameters=dict(request.parameters),
            )
            registered = catalog.list_manifests("index_daily")
            if not registered or registered[0]["manifest_id"] != manifest.manifest_id:
                raise RuntimeError("index_daily manifest was not registered in DuckDB")

    result = {
        "source":"baostock", "index_code":code, "rows":table.num_rows,
        "date_min":min(row["trade_date"] for row in rows).isoformat(),
        "date_max":max(row["trade_date"] for row in rows).isoformat(),
        "adjustment":"none", "quality_passed":report.passed,
        "manifest_id":manifest.manifest_id, "catalog_registered":True,
        "scope":"one index; <=10 calendar days",
        "storage":"temporary runner directory; not committed",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("index daily quality validation failed")


if __name__ == "__main__":
    main()
