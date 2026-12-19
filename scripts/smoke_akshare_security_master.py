"""One-symbol security-master end-to-end smoke test for configured sources."""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

from ashare_data.collection import CollectionRequest
from ashare_data.collection.security_master import (
    SecurityMasterCollector,
    fetch_akshare_security,
    fetch_baostock_security,
    fetch_efinance_security,
    TQCenterBatchSecurityMasterCollector,
    TQCENTER_SECURITY_COLUMNS,
)
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.security_pipeline import build_security_table, publish_security_dataset
from ashare_data.schema.registry import load_registry


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch exactly one security record.")
    parser.add_argument("--security-code", required=True, help="One explicit code, e.g. 600000.SH")
    parser.add_argument("--source", choices=("akshare", "baostock", "efinance", "tqcenter"), default="baostock")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    args = parser.parse_args()

    code = args.security_code.strip().upper()
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
        raise SystemExit("security-code must be exactly one code with .SH, .SZ or .BJ suffix")

    if args.source == "tqcenter":
        collector = TQCenterBatchSecurityMasterCollector(
            initialize_path=args.tqcenter_initialize_path,
        )
        columns = TQCENTER_SECURITY_COLUMNS
    else:
        if args.source == "akshare":
            fetch_one = fetch_akshare_security
            columns = {"code": "代码", "name": "名称", "list_date": "上市时间"}
        elif args.source == "baostock":
            fetch_one = fetch_baostock_security
            columns = {"code": "代码", "name": "名称", "list_date": "上市时间", "delisting_date": "退市时间", "status": "状态"}
        else:
            fetch_one = fetch_efinance_security
            columns = {"code": "代码", "name": "名称"}
        collector = SecurityMasterCollector(args.source, fetch_one, columns)
    request = CollectionRequest(
        args.source, "security_master", f"manual-one-symbol-{args.source}",
        security_codes=(code,),
    )
    raw_rows = list(collector.collect(request))
    if len(raw_rows) != 1:
        raise RuntimeError(f"Expected exactly one record, got {len(raw_rows)}")

    run_id = f"{args.source}-smoke-" + code.replace(".", "-").lower()
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml",
        ROOT / "configs/quality/rules.yaml",
    )
    table, report = build_security_table(
        raw_rows,
        source=args.source,
        columns=columns,
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator,
        run_id=run_id,
    )

    with tempfile.TemporaryDirectory(prefix=f"ashare-{args.source}-smoke-") as tmp:
        root = Path(tmp)
        data_root = root / "data"
        with MetadataCatalog(root / "catalog.duckdb") as catalog:
            catalog.register_source_registry(
                load_source_registry(ROOT / "configs/sources/registry.yaml")
            )
            manifest, _ = publish_security_dataset(
                table,
                path=data_root / "normalized/security_master/sample.parquet",
                data_root=data_root,
                manifest_root=root / "manifests",
                catalog=catalog,
                source_id=args.source,
                run_id=run_id,
                dataset_version="1.0.0",
                schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"],
                code_version=os.environ.get("GITHUB_SHA", "local"),
                quality_report=report,
            )
            registered = catalog.list_manifests("security_master")
            if not registered or registered[0]["manifest_id"] != manifest.manifest_id:
                raise RuntimeError("Manifest was not registered in DuckDB catalog")

    result = {
        "source": args.source,
        "requested_security": code,
        "returned_security": table["security_code"][0].as_py(),
        "security_name": table["security_name"][0].as_py(),
        "list_date": str(table["list_date"][0].as_py()) if table["list_date"][0].as_py() else None,
        "delisting_date": str(table["delisting_date"][0].as_py()) if table["delisting_date"][0].as_py() else None,
        "list_status": table["list_status"][0].as_py(),
        "rows": table.num_rows,
        "quality_passed": report.passed,
        "manifest_id": manifest.manifest_id,
        "catalog_registered": True,
        "fetch_scope": "one symbol; no market-wide endpoint",
        "storage": "temporary runner directory; not committed",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not report.passed:
        raise SystemExit("Quality validation failed")


if __name__ == "__main__":
    main()
