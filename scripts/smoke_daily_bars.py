"""Publish a strictly bounded one-symbol daily-bars sample to temporary storage."""
from __future__ import annotations
import argparse
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from ashare_data.collection.daily_bars import akshare_collector, baostock_collector
from ashare_data.collection.protocol import CollectionRequest
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator

ROOT=Path(__file__).resolve().parents[1]


def _write_step_summary(markdown: str) -> None:
    """Expose smoke outcomes in the GitHub Actions job summary when available."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as stream:
            stream.write(markdown.rstrip() + "\n")


def main() -> None:
    parser=argparse.ArgumentParser(description="Fetch a CI smoke sample (one security, at most 10 calendar days).")
    parser.add_argument("--source",choices=("baostock","akshare"),default="baostock")
    parser.add_argument("--security-code",default="600000.SH")
    parser.add_argument("--start-date",required=True,help="YYYY-MM-DD, inclusive")
    parser.add_argument("--end-date",required=True,help="YYYY-MM-DD, inclusive")
    args=parser.parse_args()
    code=args.security_code.strip().upper()
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)",code):
        raise SystemExit("security-code must be exactly one code with .SH, .SZ or .BJ suffix")
    start,end=date.fromisoformat(args.start_date),date.fromisoformat(args.end_date)
    if start > end or (end-start).days > 9:
        raise SystemExit("CI smoke scope is limited to an inclusive range of at most 10 calendar days")
    request=CollectionRequest(args.source,"stock_daily",
        f"{args.source}-daily-smoke-{code.replace('.','-')}-{start:%Y%m%d}-{end:%Y%m%d}",
        start_date=start,end_date=end,security_codes=(code,),
        parameters={"adjustment":"none","max_securities":1,"max_calendar_days":10})
    collector=baostock_collector() if args.source=="baostock" else akshare_collector()
    try:
        rows=collector.collect(request)
    except RuntimeError as exc:
        # Eastmoney Push2 may temporarily rate-limit shared CI runner IPs.
        # Do not retry: repeated calls can extend the provider's cooldown.
        if args.source == "akshare" and "Push2RateLimitError" in str(exc):
            deferred = {
                "source": args.source,
                "security_code": code,
                "requested_start_date": start.isoformat(),
                "requested_end_date": end.isoformat(),
                "status": "deferred_rate_limited",
                "live_validation": "not_completed",
                "reason": "Eastmoney Push2 rate limit; no automatic retry performed",
            }
            print(json.dumps(deferred, ensure_ascii=False, indent=2))
            _write_step_summary(
                "## Daily-bars live smoke: deferred\n\n"
                f"- Source: `{args.source}`\n"
                f"- Security: `{code}`\n"
                "- Result: Eastmoney Push2 rate limit; no retry was attempted.\n"
                "- Interpretation: live validation is **not completed**; this is not a data-pass result."
            )
            return
        raise
    validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
    table,report=build_dataset_table(rows,dataset_name="stock_daily",
        registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,
        run_id=request.run_id,max_rows=10,expected_start_date=start,expected_end_date=end)
    with tempfile.TemporaryDirectory(prefix=f"ashare-{args.source}-daily-") as tmp:
        root=Path(tmp); data_root=root/"data"
        with MetadataCatalog(root/"catalog.duckdb") as catalog:
            catalog.register_source_registry(load_source_registry(ROOT/"configs/sources/registry.yaml"))
            manifest,_=publish_dataset(table,dataset_name="stock_daily",
                path=data_root/"normalized/market/stock_daily/sample.parquet",
                data_root=data_root,manifest_root=root/"manifests",catalog=catalog,
                source_id=args.source,run_id=request.run_id,dataset_version="1.0.0",
                schema_registry_path=ROOT/"configs/schemas/registry.yaml",
                code_version=os.environ.get("GITHUB_SHA","local"),quality_report=report,
                min_date=min(row["trade_date"] for row in rows),
                max_date=max(row["trade_date"] for row in rows),parameters=dict(request.parameters))
            registered=catalog.list_manifests("stock_daily")
            if not registered or registered[0]["manifest_id"]!=manifest.manifest_id:
                raise RuntimeError("stock_daily manifest was not registered in DuckDB")
    print(json.dumps({"source":args.source,"security_code":code,"rows":table.num_rows,
        "date_min":min(row["trade_date"] for row in rows).isoformat(),
        "date_max":max(row["trade_date"] for row in rows).isoformat(),
        "adjustment":"none","quality_passed":report.passed,
        "manifest_id":manifest.manifest_id,"catalog_registered":True,
        "scope":"one security; <=10 calendar days",
        "storage":"temporary runner directory; not committed"},ensure_ascii=False,indent=2))
    _write_step_summary(
        "## Daily-bars live smoke: " + ("passed" if report.passed else "quality check failed") + "\n\n"
        f"- Source: `{args.source}`\n- Security: `{code}`\n"
        f"- Rows: {table.num_rows}\n- Quality passed: `{report.passed}`\n"
        "- Scope: one security, at most 10 calendar days."
    )
    if not report.passed: raise SystemExit("Quality validation failed")

if __name__=="__main__": main()
