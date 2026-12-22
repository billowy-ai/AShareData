"""Audit normalized daily bars and optionally publish a DERIVED report."""
from __future__ import annotations
import argparse, json
from datetime import date, datetime, timezone
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.market_data_reconciliation import audit_stock_daily_coverage, reconcile_stock_daily_sources

def _parse_input(value: str):
    if "=" not in value: raise ValueError("each --input must use source_id=parquet_path")
    source_id, raw_path=value.split("=",1)
    if source_id not in {"baostock","akshare","tqcenter","preferred"} or not raw_path:
        raise ValueError("input source must be baostock, akshare, tqcenter, or preferred with a path")
    return source_id,Path(raw_path)

def _publish_derived_report(*,output,data_root,manifest_root,catalog_path,parent_manifest_ids,run_id,code_version):
    from ashare_data.metadata import build_manifest,file_record,write_manifest,MetadataCatalog
    from ashare_data.metadata.source_registry import load_source_registry
    from ashare_data.schema import load_registry
    root=data_root.resolve(); target=output.resolve()
    try: target.relative_to(root)
    except ValueError as exc: raise ValueError("DERIVED report output must be located inside data_root") from exc
    report=json.loads(target.read_text(encoding="utf-8"))
    counts=report.get("counts",{})
    row_count=report.get("row_count",sum(int(value) for value in counts.values()))
    if not isinstance(row_count,int) or isinstance(row_count,bool) or row_count<0:
        raise ValueError("reconciliation report row_count must be a non-negative integer")
    schema_registry=Path(__file__).resolve().parents[1]/"configs/schemas/registry.yaml"
    schema_version=load_registry(schema_registry)["schema_registry_version"]
    quality_status="failed" if (
        int(counts.get("mismatch",0)) or int(counts.get("coverage_gap",0))
        or (report.get("coverage_audit") and report["coverage_audit"].get("status") != "complete")
        or int(report.get("preferred_conflict_rows", 0))
    ) else "passed"
    manifest=build_manifest(dataset_name="daily_bars_reconciliation",dataset_version="1.0.0",
        layer="DERIVED",source_id=None,collected_at=datetime.now(timezone.utc),run_id=run_id,
        schema_registry_version=schema_version,code_version=code_version,
        files=[file_record(target,root=root,row_count=row_count)],row_count=row_count,
        parent_manifest_ids=parent_manifest_ids,
        parameters={"report_type":"cross_source_daily_bars_reconciliation","counts":counts,
                    "preferred_conflict_rows":report.get("preferred_conflict_rows",0),
                    "coverage_audit_status":report.get("coverage_audit",{}).get("status") if report.get("coverage_audit") else None},
        quality_status=quality_status)
    manifest_path=write_manifest(manifest,manifest_root)
    with MetadataCatalog(catalog_path) as catalog:
        registry=Path(__file__).resolve().parents[1]/"configs/sources/registry.yaml"
        catalog.register_source_registry(load_source_registry(registry))
        catalog.register_manifest(manifest,manifest_path=manifest_path)
        missing=set(parent_manifest_ids)-set(catalog.lineage(manifest.manifest_id))
        if missing: raise RuntimeError(f"failed to register lineage parents: {sorted(missing)}")
    return manifest.manifest_id

def main():
    parser=argparse.ArgumentParser(description="Compare normalized daily bars and audit expected coverage.")
    parser.add_argument("--input",action="append",required=True,metavar="SOURCE=PARQUET")
    parser.add_argument("--output",required=True)
    parser.add_argument("--data-root")
    parser.add_argument("--manifest-root")
    parser.add_argument("--catalog-path")
    parser.add_argument("--parent-manifest",action="append",default=[])
    parser.add_argument("--calendar-parquet", help="Normalized trade_calendar Parquet")
    parser.add_argument("--security-ranges-json", help="JSON with securities and [valid_from, valid_to) ranges")
    parser.add_argument("--calendar-coverage-json", help="Coverage audit JSON produced by collect_trade_calendar.py")
    parser.add_argument("--trading-status-parquet", help="Normalized trading_status_events Parquet")
    parser.add_argument("--suspension-events-complete", action="store_true",
                        help="Assert that the supplied trading-status event history is complete for this range")
    parser.add_argument("--run-id",default="daily-bars-reconciliation")
    parser.add_argument("--code-version",default="working-tree")
    args=parser.parse_args()
    inputs=[_parse_input(v) for v in args.input]
    if len({source for source,_ in inputs})!=len(inputs):
        raise SystemExit("each source may be supplied only once")
    source_rows={}
    for source,path in inputs:
        if not path.is_file():
            raise SystemExit(f"input Parquet does not exist: {path}")
        source_rows[source]=pq.read_table(path).to_pylist()

    comparison_rows={key:value for key,value in source_rows.items() if key!="preferred"}
    report=reconcile_stock_daily_sources(comparison_rows) if comparison_rows else []
    coverage_audit=None
    preferred_conflicts = 0
    if "preferred" in source_rows:
        preferred_conflicts = sum(
            row.get("reconciliation_status") in {"conflict", "mismatch"}
            or row.get("conflicts_json") not in (None, "", "[]")
            for row in source_rows["preferred"]
        )
    if bool(args.calendar_parquet) != bool(args.security_ranges_json):
        raise SystemExit("--calendar-parquet and --security-ranges-json must be supplied together")
    if args.calendar_coverage_json and not args.calendar_parquet:
        raise SystemExit("--calendar-coverage-json requires --calendar-parquet and --security-ranges-json")
    if args.suspension_events_complete and not args.trading_status_parquet:
        raise SystemExit("--suspension-events-complete requires --trading-status-parquet")
    if args.calendar_parquet:
        calendar_path=Path(args.calendar_parquet)
        ranges_path=Path(args.security_ranges_json)
        if not calendar_path.is_file() or not ranges_path.is_file():
            raise SystemExit("calendar Parquet and security-ranges JSON must exist")
        calendar_rows=pq.read_table(calendar_path).to_pylist()
        with ranges_path.open("r",encoding="utf-8") as stream:
            ranges_payload=json.load(stream)
        ranges={}
        for item in ranges_payload.get("securities",[]):
            ranges[item["security_code"]]=(
                date.fromisoformat(item["valid_from"]),
                date.fromisoformat(item["valid_to"]) if item.get("valid_to") else None,
            )
        expected_dates=[
            row["trade_date"] for row in calendar_rows
            if row.get("market")=="CN" and row.get("is_open") is True
        ]
        calendar_baseline_complete=False
        if args.calendar_coverage_json:
            evidence_path=Path(args.calendar_coverage_json)
            if not evidence_path.is_file():
                raise SystemExit(f"calendar coverage evidence does not exist: {evidence_path}")
            with evidence_path.open("r",encoding="utf-8") as stream:
                evidence=json.load(stream)
            if "coverage_report" in evidence:
                evidence=evidence["coverage_report"]
            calendar_baseline_complete=(
                evidence.get("baseline_unobserved_dates")==0
                and evidence.get("unknown_dates")==0
                and evidence.get("market")=="CN"
            )
        suspension_events=[]
        if args.trading_status_parquet:
            status_path=Path(args.trading_status_parquet)
            if not status_path.is_file():
                raise SystemExit(f"trading-status Parquet does not exist: {status_path}")
            suspension_events=pq.read_table(status_path).to_pylist()
        coverage_rows=(
            {"preferred":source_rows["preferred"]}
            if "preferred" in source_rows else comparison_rows
        )
        coverage_audit=audit_stock_daily_coverage(
            coverage_rows, expected_trade_dates=expected_dates,
            security_ranges=ranges,
            calendar_baseline_complete=calendar_baseline_complete,
            suspension_events=suspension_events,
            suspension_events_complete=args.suspension_events_complete,
        )

    counts={status:sum(row["comparison_status"]==status for row in report)
            for status in ("matched","mismatch","coverage_gap","single_source")}
    output=Path(args.output)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps({
        "counts":counts,"row_count":len(report),"rows":report,
        "coverage_audit":coverage_audit,
        "preferred_conflict_rows":preferred_conflicts,
    },ensure_ascii=False,indent=2,default=str),encoding="utf-8")

    manifest_id=None
    publication=(args.data_root,args.manifest_root,args.catalog_path)
    if any(publication):
        if not all(publication):
            raise SystemExit("--data-root, --manifest-root and --catalog-path must be supplied together")
        if not args.parent_manifest:
            raise SystemExit("DERIVED publication requires at least one --parent-manifest")
        manifest_id=_publish_derived_report(
            output=output,data_root=Path(args.data_root),
            manifest_root=Path(args.manifest_root),catalog_path=Path(args.catalog_path),
            parent_manifest_ids=args.parent_manifest,run_id=args.run_id,
            code_version=args.code_version,
        )
    print(json.dumps({
        "input_sources":[source for source,_ in inputs],
        "row_count":len(report),"counts":counts,
        "output":str(output.resolve()),
        "coverage_audit":coverage_audit,
        "preferred_conflict_rows":preferred_conflicts,
        "derived_manifest_id":manifest_id,
    },ensure_ascii=False,indent=2))
    if counts["mismatch"] or counts["coverage_gap"] or (
        coverage_audit and coverage_audit["status"] != "complete"
    ) or preferred_conflicts:
        raise SystemExit(
            "daily-bars reconciliation/coverage audit found conflicts, gaps, "
            "or an unverified calendar/suspension baseline; inspect the report"
        )


if __name__=="__main__": main()
