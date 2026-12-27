"""Collect a bounded CNINFO risk-announcement metadata sample.

One security, one category, at most seven calendar days and one API page (<=30 rows).
This stores announcement candidates only; it does not infer effective ST/delisting events.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.security_events import (
    CNINFO_CATEGORIES, CNInfoEventAnnouncementCollector,
    normalize_cninfo_event_announcements,
)
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog, file_record, read_manifest
from ashare_data.quality.validator import QualityValidator
from ashare_data.schema import load_registry

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-code", required=True, help="Exactly one CODE.SH/SZ/BJ")
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--category", choices=tuple(CNINFO_CATEGORIES), default="风险提示")
    parser.add_argument("--max-rows", type=int, default=30)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--raw-root", default="data/raw")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    args = parser.parse_args()

    start_date, end_date = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if not 1 <= args.max_rows <= 30:
        raise SystemExit("--max-rows must be between 1 and 30")

    collector = CNInfoEventAnnouncementCollector()
    collectors = CollectorRegistry()
    collectors.register(collector)
    data_root, raw_root = Path(args.data_root).resolve(), Path(args.raw_root).resolve()
    manifest_root, catalog_path = Path(args.manifest_root).resolve(), Path(args.catalog_path).resolve()
    request = CollectionRequest(
        source_id="cninfo", dataset_name="security_event_announcements", run_id=args.run_id,
        start_date=start_date, end_date=end_date, security_codes=(args.security_code.strip().upper(),),
        parameters={"category": args.category, "max_rows": args.max_rows,
                    "request_page_limit": 1, "max_retries": 0},
    )

    with MetadataCatalog(catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root, manifest_root=manifest_root, catalog=catalog,
            collectors=collectors, code_version=args.code_version,
            schema_registry_version=load_registry(ROOT / "configs/schemas/registry.yaml")["schema_registry_version"], max_retries=0,
        )
        raw_result = engine.run(request)
        raw_rows = [
            json.loads(line) for line in raw_result.raw_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if collector.last_result_metadata:
            metadata = {
                "total_count": collector.last_result_metadata["total_count"],
                "truncated": collector.last_result_metadata["truncated"],
            }
        elif raw_rows:
            metadata = {
                "total_count": int(raw_rows[0]["_query_total_count"]),
                "truncated": bool(raw_rows[0]["_query_truncated"]),
            }
        else:
            metadata = {"total_count": 0, "truncated": False}
        if metadata["total_count"] > 0 and not raw_rows:
            raise RuntimeError("CNINFO reported announcements but returned no rows; refusing incomplete publication")
        source_rows = [{key: value for key, value in row.items()
                        if not key.startswith("_query_") and key != "security_code"}
                       for row in raw_rows]
        normalized = normalize_cninfo_event_announcements(
            {
                "security_code": request.security_codes[0], "category": args.category,
                "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
                "total_count": metadata["total_count"], "returned_count": len(source_rows),
                "truncated": metadata["truncated"], "max_rows": args.max_rows,
                "request_count": 2, "rows": source_rows,
            },
            collected_at=datetime.now(timezone.utc), max_rows=args.max_rows,
        )
        validator = QualityValidator(
            ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
        )
        table, quality_report = build_dataset_table(
            normalized, dataset_name="security_event_announcements",
            registry_path=ROOT / "configs/schemas/registry.yaml", validator=validator,
            run_id=args.run_id,
        )
        existing = [
            item for item in catalog.list_manifests("security_event_announcements")
            if item["run_id"] == args.run_id
        ]
        if existing:
            if len(existing) != 1:
                raise RuntimeError("multiple normalized manifests share this run_id")
            old = read_manifest(existing[0]["manifest_path"])
            if (old.source_id != "cninfo" or old.code_version != args.code_version
                    or raw_result.manifest_id not in old.parent_manifest_ids
                    or old.quality_status != "passed"):
                raise ValueError("run_id already exists for a different CNINFO announcement query")
            for item in old.files:
                if file_record(data_root / item.path, root=data_root) != item:
                    raise RuntimeError(f"published announcement file failed integrity check: {item.path}")
            print(json.dumps({
                "row_count": old.row_count, "manifest_id": old.manifest_id,
                "raw_manifest_id": raw_result.manifest_id, "reused": True,
                **metadata,
            }, ensure_ascii=False, indent=2))
            return 0

        dates = [row["announcement_date"] for row in normalized]
        manifest, manifest_path = publish_dataset(
            table, dataset_name="security_event_announcements",
            path=data_root / "normalized" / "events" / "security_event_announcements" / f"{args.run_id}.parquet",
            data_root=data_root, manifest_root=manifest_root, catalog=catalog,
            source_id="cninfo", run_id=args.run_id, dataset_version="1.0.0",
            schema_registry_path=ROOT / "configs/schemas/registry.yaml",
            code_version=args.code_version, quality_report=quality_report,
            parent_manifest_ids=[raw_result.manifest_id],
            min_date=min(dates) if dates else None, max_date=max(dates) if dates else None,
            parameters={
                "security_code": request.security_codes[0], "category": args.category,
                "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
                "max_rows": args.max_rows, "request_page_limit": 1,
                "total_count": metadata["total_count"], "returned_count": len(normalized),
                "truncated": metadata["truncated"], "request_count": 2,
            },
        )
        print(json.dumps({
            "row_count": table.num_rows, "manifest_id": manifest.manifest_id,
            "manifest_path": str(manifest_path), "raw_manifest_id": raw_result.manifest_id,
            "raw_rows": raw_result.row_count, "reused": False, **metadata,
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
