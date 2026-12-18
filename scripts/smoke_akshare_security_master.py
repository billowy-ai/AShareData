"""One-symbol, manual AKShare security-master end-to-end smoke test."""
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
)
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.security_pipeline import build_security_table, publish_security_dataset


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch exactly one AKShare security record.")
    parser.add_argument("--security-code", required=True, help="One explicit code, e.g. 600000.SH")
    args = parser.parse_args()

    code = args.security_code.strip().upper()
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
        raise SystemExit("security-code must be exactly one code with .SH, .SZ or .BJ suffix")

    # The collector receives one explicit code and calls one per-symbol endpoint.
    collector = SecurityMasterCollector(
        "akshare", fetch_akshare_security, {"code": "代码"}
    )
    request = CollectionRequest(
        "akshare", "security_master", "manual-one-symbol-smoke",
        security_codes=(code,),
    )
    raw_rows = list(collector.collect(request))
    if len(raw_rows) != 1:
        raise RuntimeError(f"Expected exactly one record, got {len(raw_rows)}")

    run_id = "akshare-smoke-" + code.replace(".", "-").lower()
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml",
        ROOT / "configs/quality/rules.yaml",
    )
    table, report = build_security_table(
        raw_rows,
        source="akshare",
        columns={
            "code": "security_code",
            "name": "名称",
            "list_date": "上市时间",
        },
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator,
        run_id=run_id,
    )

    # All generated files live in a temporary Actions runner directory.
    with tempfile.TemporaryDirectory(prefix="ashare-akshare-smoke-") as tmp:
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
                source_id="akshare",
                run_id=run_id,
                dataset_version="1.0.0",
                schema_registry_version="1.0.0",
                code_version=os.environ.get("GITHUB_SHA", "local"),
                quality_report=report,
            )
            registered = catalog.list_manifests("security_master")
            if not registered or registered[0]["manifest_id"] != manifest.manifest_id:
                raise RuntimeError("Manifest was not registered in DuckDB catalog")

    result = {
        "requested_security": code,
        "returned_security": table["security_code"][0].as_py(),
        "security_name": table["security_name"][0].as_py(),
        "list_date": str(table["list_date"][0].as_py()) if table["list_date"][0].as_py() else None,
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
