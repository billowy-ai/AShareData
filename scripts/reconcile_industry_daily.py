#!/usr/bin/env python3
"""Audit preferred industry daily coverage against the CN trading calendar."""
from __future__ import annotations
import argparse,json
from datetime import date
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.collection.industry import audit_industry_daily_coverage


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--industry-daily-parquet",type=Path,required=True)
    p.add_argument("--calendar-parquet",type=Path,required=True)
    p.add_argument("--industry-ranges-json",type=Path,required=True)
    p.add_argument("--calendar-coverage-json",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    for path in (a.industry_daily_parquet,a.calendar_parquet,a.industry_ranges_json,a.calendar_coverage_json):
        if not path.is_file(): raise SystemExit(f"input file does not exist: {path}")
    rows=pq.read_table(a.industry_daily_parquet).to_pylist()
    calendar=pq.read_table(a.calendar_parquet).to_pylist()
    dates=[r["trade_date"] for r in calendar if r.get("market")=="CN" and r.get("is_open") is True]
    payload=json.loads(a.industry_ranges_json.read_text(encoding="utf-8"))
    ranges={}
    for row in payload.get("industries",[]):
        key=(row["classification_system"],row["classification_version"],row["industry_code"])
        ranges[key]=(date.fromisoformat(row["valid_from"]),
                     date.fromisoformat(row["valid_to"]) if row.get("valid_to") else None)
    evidence=json.loads(a.calendar_coverage_json.read_text(encoding="utf-8"))
    if "coverage_report" in evidence: evidence=evidence["coverage_report"]
    baseline=(
        evidence.get("market")=="CN"
        and evidence.get("baseline_unobserved_dates")==0
        and evidence.get("unknown_dates")==0
    )
    report=audit_industry_daily_coverage(
        {"preferred":rows},expected_trade_dates=dates,
        industry_ranges=ranges,calendar_baseline_complete=baseline,
    )
    report["preferred_conflict_rows"] = sum(
        row.get("reconciliation_status") == "conflict"
        or row.get("conflicts_json") not in (None, "", "[]")
        for row in rows
    )
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if report["status"]!="complete" or report["preferred_conflict_rows"]:
        raise SystemExit("industry daily coverage is incomplete or calendar baseline is unverified")


if __name__=="__main__": main()
