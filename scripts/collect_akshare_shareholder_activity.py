#!/usr/bin/env python3
"""Collect Eastmoney shareholder/float-holder, restricted-release and block-trade RAW data."""
from __future__ import annotations
import argparse,json,os
from datetime import date
from pathlib import Path
from ashare_data.collection.akshare_shareholder_activity import AKShareShareholderActivityCollector
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest,CollectorRegistry
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.shareholder_market_activity import build_akshare_market_activity_table, publish_akshare_market_activity_dataset

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--event-types",required=True,help="Comma-separated: top10_holders,free_top10_holders,restricted_release,block_trade")
    p.add_argument("--report-dates",default="",help="Comma-separated YYYYMMDD report periods for top10 datasets")
    p.add_argument("--start-date",default="")
    p.add_argument("--end-date",default="")
    p.add_argument("--holder-types",default="个人,基金,QFII,社保,券商,信托")
    p.add_argument("--change-types",default="新进,增加,不变,减少")
    p.add_argument("--max-total-rows",type=int,default=1000000)
    p.add_argument("--run-id",required=True)
    p.add_argument("--data-root",type=Path,default=ROOT/"data")
    p.add_argument("--raw-root",type=Path,default=ROOT/"data"/"raw")
    p.add_argument("--manifest-root",type=Path,default=ROOT/"metadata"/"manifests")
    p.add_argument("--catalog-path",type=Path,default=ROOT/"metadata"/"catalog.duckdb")
    p.add_argument("--code-version",default=os.environ.get("GITHUB_SHA","local"))
    a=p.parse_args()
    event_types=tuple(dict.fromkeys(x.strip() for x in a.event_types.split(",") if x.strip()))
    report_dates=tuple(dict.fromkeys(x.strip() for x in a.report_dates.split(",") if x.strip()))
    start=a.start_date.replace("-","") if a.start_date else None
    end=a.end_date.replace("-","") if a.end_date else None
    if any(x not in {"top10_holders","free_top10_holders","restricted_release","block_trade"} for x in event_types):
        raise SystemExit("unsupported --event-types")
    if ({"top10_holders","free_top10_holders"}&set(event_types)) and not report_dates:
        raise SystemExit("top10 event types require --report-dates")
    if ({"restricted_release","block_trade"}&set(event_types)) and (not start or not end or start>end):
        raise SystemExit("restricted_release/block_trade require a valid --start-date/--end-date")
    start_date=date.fromisoformat(f"{start[:4]}-{start[4:6]}-{start[6:]}") if start else date(1900,1,1)
    end_date=date.fromisoformat(f"{end[:4]}-{end[4:6]}-{end[6:]}") if end else date(2200,1,1)
    source_registry=ROOT/"configs"/"sources"/"registry.yaml"
    collector=AKShareShareholderActivityCollector()
    collectors=CollectorRegistry();collectors.register(collector)
    request=CollectionRequest(
        source_id="akshare",dataset_name="shareholder_activity_raw",
        run_id=a.run_id,start_date=start_date,end_date=end_date,security_codes=(),
        parameters={
            "event_types":list(event_types),"report_dates":list(report_dates),
            "start_date":start,"end_date":end,
            "holder_types":[x.strip() for x in a.holder_types.split(",") if x.strip()],
            "change_types":[x.strip() for x in a.change_types.split(",") if x.strip()],
            "max_total_rows":a.max_total_rows,
        },
    )
    with MetadataCatalog(a.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(source_registry))
        engine=CollectionEngine(
            registry_path=source_registry,raw_root=a.raw_root,
            manifest_root=a.manifest_root,catalog=catalog,
            collectors=collectors,code_version=a.code_version,
        )
        result=engine.run(request)
        raw_rows=[json.loads(line) for line in result.raw_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not raw_rows:
            print(json.dumps({"status":"no_source_rows","raw_manifest_id":result.manifest_id},ensure_ascii=False,indent=2))
            return 0
        schema=ROOT/"configs"/"schemas"/"registry.yaml"
        validator=QualityValidator(schema,ROOT/"configs"/"quality"/"rules.yaml")
        table,report=build_akshare_market_activity_table(
            raw_rows,registry_path=schema,validator=validator,run_id=a.run_id,
        )
        manifest,manifest_path=publish_akshare_market_activity_dataset(
            table,data_root=a.data_root,manifest_root=a.manifest_root,catalog=catalog,
            run_id=a.run_id,schema_registry_path=schema,code_version=a.code_version,
            quality_report=report,raw_manifest_id=result.manifest_id,
        )
    print(json.dumps({
        "status":"completed","dataset":"shareholder_market_activity",
        "source_id":"akshare","event_types":event_types,"report_dates":report_dates,
        "raw_row_count":result.row_count,"normalized_row_count":table.num_rows,
        "raw_manifest_id":result.manifest_id,"normalized_manifest_id":manifest.manifest_id,
        "manifest_path":str(manifest_path),"quality_passed":report.passed,
    },ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__": main()
