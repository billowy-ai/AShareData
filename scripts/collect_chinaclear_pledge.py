#!/usr/bin/env python3
"""Collect ChinaClear weekly pledge snapshots using the CN trading calendar."""
from __future__ import annotations
import argparse,json,os
from collections import defaultdict
from datetime import date
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.collection.chinaclear_pledge import ChinaClearPledgeCollector
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest,CollectorRegistry
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.shareholder_pledge import build_chinaclear_pledge_table,publish_chinaclear_pledge_dataset

ROOT=Path(__file__).resolve().parents[1]


def _weekly_last_dates(calendar_rows,start,end):
    weeks=defaultdict(list)
    for row in calendar_rows:
        if row.get("market")!="CN" or row.get("is_open") is not True: continue
        day=row["trade_date"]
        iso=day.isocalendar()
        weeks[(iso.year,iso.week)].append(day)
    return sorted(
        max(days) for days in weeks.values()
        if start<=max(days)<=end and max(days)>=date(2018,3,9)
    )


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calendar-parquet",type=Path,required=True,
                   help="Full CN calendar, including dates after --end-date to determine each week's last trading day")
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
    if start>end or not a.calendar_parquet.is_file(): raise SystemExit("invalid date range or calendar file")
    calendar_rows=pq.read_table(a.calendar_parquet).to_pylist()
    query_dates=_weekly_last_dates(calendar_rows,start,end)
    if not query_dates: raise SystemExit("no weekly last-trading-day dates in requested range")
    source_registry=ROOT/"configs"/"sources"/"registry.yaml"
    collector=ChinaClearPledgeCollector()
    collectors=CollectorRegistry();collectors.register(collector)
    request=CollectionRequest(
        source_id="chinaclear",dataset_name="shareholder_pledge_raw",
        run_id=a.run_id,start_date=start,end_date=end,security_codes=(),
        parameters={"query_dates":[x.strftime("%Y%m%d") for x in query_dates]},
    )
    with MetadataCatalog(a.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(source_registry))
        engine=CollectionEngine(
            registry_path=source_registry,raw_root=a.raw_root,
            manifest_root=a.manifest_root,catalog=catalog,
            collectors=collectors,code_version=a.code_version,
        )
        raw=engine.run(request)
        raw_rows=[json.loads(x) for x in raw.raw_file.read_text(encoding="utf-8").splitlines() if x.strip()]
        pledge_rows=[x for x in raw_rows if x.get("record_type")=="pledge_ratio"]
        missing_dates=[x["query_date"] for x in raw_rows if x.get("record_type")=="query_status"]
        if not pledge_rows:
            print(json.dumps({"status":"no_pledge_rows","raw_manifest_id":raw.manifest_id,
                "query_dates":[x.strftime("%Y%m%d") for x in query_dates],
                "missing_dates":missing_dates},ensure_ascii=False,indent=2))
            return 0
        schema=ROOT/"configs"/"schemas"/"registry.yaml"
        validator=QualityValidator(schema,ROOT/"configs"/"quality"/"rules.yaml")
        table,report=build_chinaclear_pledge_table(
            raw_rows,registry_path=schema,validator=validator,run_id=a.run_id,
        )
        manifest,manifest_path=publish_chinaclear_pledge_dataset(
            table,data_root=a.data_root,manifest_root=a.manifest_root,
            catalog=catalog,run_id=a.run_id,schema_registry_path=schema,
            code_version=a.code_version,quality_report=report,
            raw_manifest_id=raw.manifest_id,
            query_dates=[x.strftime("%Y%m%d") for x in query_dates],
            missing_dates=missing_dates,
        )
    print(json.dumps({"status":"completed","dataset":"shareholder_pledge",
        "row_count":table.num_rows,"query_dates":[x.strftime("%Y%m%d") for x in query_dates],
        "missing_dates":missing_dates,"raw_manifest_id":raw.manifest_id,
        "manifest_id":manifest.manifest_id,"manifest_path":str(manifest_path),
        "pit_usable":False,"quality_passed":report.passed},ensure_ascii=False,indent=2))


if __name__=="__main__": main()
