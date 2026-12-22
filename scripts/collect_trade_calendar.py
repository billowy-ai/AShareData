"""Local market-calendar collection with RAW and canonical NORMALIZED publication."""
from __future__ import annotations
import argparse,importlib,json,os
from datetime import date,datetime,timezone
from pathlib import Path
from typing import Any
from ashare_data.calendar import audit_trade_calendar_coverage,build_trade_calendar_health_report,reconcile_market_trade_calendar
from ashare_data.collection.calendar import AKShareCalendarCollector,BaoStockCalendarCollector,TQCenterCalendarCollector,fetch_akshare_trading_dates,fetch_baostock_trade_calendar,fetch_tqcenter_trading_dates,tqcenter_calendar_fetcher
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest,CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table,publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator
ROOT=Path(__file__).resolve().parents[1]
def load_callable(spec:str):
    if ":" not in spec: raise ValueError("callable must use module.path:attribute")
    module,attr=spec.split(":",1); value:Any=importlib.import_module(module)
    for part in attr.split("."): value=getattr(value,part)
    if not callable(value): raise TypeError(f"{spec} is not callable")
    return value
def main():
    p=argparse.ArgumentParser(description="Collect a market calendar locally into RAW and NORMALIZED layers.")
    p.add_argument("--market",default="CN",choices=("CN",)); p.add_argument("--start-date",required=True); p.add_argument("--end-date",required=True)
    p.add_argument("--sources",default="tqcenter,baostock,akshare"); p.add_argument("--tqcenter-callable"); p.add_argument("--tqcenter-initialize-path",default=str(Path(__file__).resolve()))
    p.add_argument("--data-root",default="data"); p.add_argument("--manifest-root",default="manifests"); p.add_argument("--catalog-path",default="catalog.duckdb")
    p.add_argument("--run-id",required=True); p.add_argument("--code-version",default=os.environ.get("GITHUB_SHA","local")); a=p.parse_args()
    start=date.fromisoformat(a.start_date); end=date.fromisoformat(a.end_date)
    if start>end: raise SystemExit("--start-date cannot be later than --end-date")
    sources=tuple(dict.fromkeys(x.strip().lower() for x in a.sources.split(",") if x.strip()))
    allowed={"baostock","akshare","tqcenter"}
    if "baostock" not in sources or set(sources)-allowed: raise SystemExit("BaoStock is required; sources: baostock,akshare,tqcenter")
    fetchers={"baostock":fetch_baostock_trade_calendar,"akshare":fetch_akshare_trading_dates}
    if "tqcenter" in sources:
        if a.tqcenter_callable:
            fetchers["tqcenter"]=tqcenter_calendar_fetcher(load_callable(a.tqcenter_callable),market="SH")
        else:
            fetchers["tqcenter"]=lambda start,end: fetch_tqcenter_trading_dates(
                start,end,initialize_path=a.tqcenter_initialize_path,market="SH")
    collectors={"baostock":BaoStockCalendarCollector(fetchers["baostock"]),"akshare":AKShareCalendarCollector(fetchers["akshare"])}
    if "tqcenter" in sources: collectors["tqcenter"]=TQCenterCalendarCollector(fetchers["tqcenter"])
    data=Path(a.data_root).resolve(); manifest_root=Path(a.manifest_root).resolve(); catalog_path=Path(a.catalog_path).resolve()
    collected_at=datetime.now(timezone.utc); raw_results={}; source_records={}
    with MetadataCatalog(catalog_path) as catalog:
        registry=CollectorRegistry()
        for source in sources: registry.register(collectors[source])
        engine=CollectionEngine(registry_path=ROOT/"configs/sources/registry.yaml",raw_root=data/"raw",manifest_root=manifest_root,catalog=catalog,collectors=registry,code_version=a.code_version)
        for source in sources:
            req=CollectionRequest(source,"trade_calendar_raw",f"{a.run_id}-{source}",start_date=start,end_date=end,parameters={"market":a.market})
            result=engine.run(req); raw_results[source]=result
            with result.raw_file.open(encoding="utf-8") as stream: source_records[source]=[json.loads(line) for line in stream if line.strip()]
        primary_source="tqcenter" if "tqcenter" in sources else "baostock"
        rows,warnings=reconcile_market_trade_calendar(source_records,market=a.market,collected_at=collected_at,start_date=start,end_date=end,primary_source=primary_source)
        coverage=audit_trade_calendar_coverage(source_records,rows,market=a.market,start_date=start,end_date=end,baseline_source="baostock")\n        health=build_trade_calendar_health_report(coverage,warnings)
        if not rows: raise ValueError("no market-calendar observations collected")
        validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
        table,report=build_dataset_table(rows,dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id=a.run_id,expected_start_date=start,expected_end_date=end)
        manifest,path=publish_dataset(table,dataset_name="trade_calendar",path=data/"normalized"/"market"/"trade_calendar"/a.market/f"{a.run_id}.parquet",data_root=data,manifest_root=manifest_root,catalog=catalog,source_id=None,run_id=a.run_id,dataset_version="1.4.0",schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version=a.code_version,quality_report=report,parent_manifest_ids=tuple(raw_results[s].manifest_id for s in sources),min_date=min(r["trade_date"] for r in rows),max_date=max(r["trade_date"] for r in rows),parameters={"market":a.market,"sources":list(sources),"conflict_warnings":warnings,"coverage_report":coverage,"health_report":health})
        if not any(x["manifest_id"]==manifest.manifest_id for x in catalog.list_manifests("trade_calendar")): raise RuntimeError("trade_calendar manifest was not registered")
    print(json.dumps({"market":a.market,"raw_rows":{s:r.row_count for s,r in raw_results.items()},"normalized_rows":len(rows),"warning_count":len(warnings),"coverage_report":coverage,"health_report":health,"manifest_id":manifest.manifest_id,"manifest_path":str(path)},ensure_ascii=False,indent=2))
if __name__=="__main__": main()
