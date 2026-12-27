#!/usr/bin/env python3
"""Import externally collected trading-status evidence into the RAW/Manifest layer."""
from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.trading_status_evidence import LocalTradingStatusEvidenceCollector
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-jsonl", type=Path, required=True)
    parser.add_argument("--source-id", choices=("cninfo", "exchange_sse", "exchange_szse"), required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end or not args.input_jsonl.is_file():
        raise SystemExit("invalid date range or input file")
    import json
    raw_rows = [
        json.loads(line) for line in args.input_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    codes = tuple(sorted({str(row["security_code"]).upper() for row in raw_rows if row.get("security_code")}))
    if not codes:
        raise SystemExit("input JSONL has no security_code values")
    collector = LocalTradingStatusEvidenceCollector(args.source_id)
    collectors = CollectorRegistry()
    collectors.register(collector)
    request = CollectionRequest(
        source_id=args.source_id, dataset_name="trading_status_evidence_raw",
        run_id=args.run_id, start_date=start, end_date=end,
        security_codes=codes,
        parameters={
            "input_path": str(args.input_jsonl.resolve()),
            "imported_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    source_registry_path = ROOT / "configs" / "sources" / "registry.yaml"
    with MetadataCatalog(args.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(source_registry_path))
        engine = CollectionEngine(
            registry_path=source_registry_path, raw_root=args.raw_root,
            manifest_root=args.manifest_root, catalog=catalog,
            collectors=collectors, code_version=args.code_version,
        )
        result = engine.run(request)
    print({
        "status": "completed", "dataset": "trading_status_evidence_raw",
        "source_id": args.source_id, "row_count": result.row_count,
        "manifest_id": result.manifest_id, "raw_file": str(result.raw_file),
    })


if __name__ == "__main__":
    main()
