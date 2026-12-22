#!/usr/bin/env python3
"""Import external shareholder-event evidence into the immutable RAW layer."""
from __future__ import annotations
import argparse, json, os
from datetime import date, datetime, timezone
from pathlib import Path
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.collection.shareholder_event_evidence import LocalShareholderEventEvidenceCollector
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-jsonl",type=Path,required=True)
    p.add_argument("--source-id",choices=("cninfo","exchange_sse","exchange_szse"),required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--run-id",required=True)
    p.add_argument("--data-root",type=Path,default=ROOT/"data")
    p.add_argument("--raw-root",type=Path,default=ROOT/"data"/"raw")
    p.add_argument("--manifest-root",type=Path,default=ROOT/"metadata"/"manifests")
    p.add_argument("--catalog-path",type=Path,default=ROOT/"metadata"/"catalog.duckdb")
    p.add_argument("--code-version",default=os.environ.get("GITHUB_SHA","local"))
    a=p.parse_args()
    start,end=date.fromisoformat(a.start_date),date.fromisoformat(a.end_date)
    if start>end or not a.input_jsonl.is_file():
        raise SystemExit("invalid date range or input file")
    rows=[json.loads(x) for x in a.input_jsonl.read_text(encoding="utf-8").splitlines() if x.strip()]
    codes=tuple(sorted({str(x.get("security_code","")).upper() for x in rows if x.get("security_code")}))
    if not codes: raise SystemExit("input JSONL has no security_code values")
    registry=ROOT/"configs"/"sources"/"registry.yaml"
    collectors=CollectorRegistry()
    collectors.register(LocalShareholderEventEvidenceCollector(a.source_id))
    request=CollectionRequest(
        source_id=a.source_id,dataset_name="shareholder_event_evidence_raw",
        run_id=a.run_id,start_date=start,end_date=end,security_codes=codes,
        parameters={"input_path":str(a.input_jsonl.resolve()),
                    "imported_at":datetime.now(timezone.utc).isoformat()},
    )
    with MetadataCatalog(a.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(registry))
        engine=CollectionEngine(
            registry_path=registry,raw_root=a.raw_root,manifest_root=a.manifest_root,
            catalog=catalog,collectors=collectors,code_version=a.code_version,
        )
        result=engine.run(request)
    print(json.dumps({"status":"completed","dataset":"raw_shareholder_event_evidence_raw",
        "source_id":a.source_id,"row_count":result.row_count,"manifest_id":result.manifest_id},
        ensure_ascii=False,indent=2))


if __name__=="__main__": main()
