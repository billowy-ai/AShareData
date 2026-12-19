"""Manual one-security TQCenter professional-financial-data smoke."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ashare_data.collection.financial_data import TQCenterFinancialDataCollector
from ashare_data.collection.protocol import CollectionRequest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect a bounded raw TQCenter professional financial-data sample on Windows."
    )
    parser.add_argument("--security-code", required=True)
    parser.add_argument("--fields", required=True, help="Comma-separated FN metric codes, e.g. FN1,FN96,FN238")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--report-type", choices=("announce_time", "tag_time"), default="announce_time")
    parser.add_argument("--max-rows", type=int, default=20)
    parser.add_argument("--initialize-path", default=str(Path(__file__).resolve()))
    args = parser.parse_args()

    code = args.security_code.strip().upper()
    fields = [field.strip().upper() for field in args.fields.split(",") if field.strip()]
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if (end - start).days > 366:
        raise SystemExit("manual smoke is limited to at most 367 calendar days")
    if not 1 <= args.max_rows <= 100:
        raise SystemExit("--max-rows must be between 1 and 100")
    if not fields:
        raise SystemExit("--fields must contain at least one FN metric code")

    request = CollectionRequest(
        "tqcenter", "financial_statements_raw",
        f"tq-financial-smoke-{code.replace('.', '-')}-{start:%Y%m%d}",
        start_date=start, end_date=end, security_codes=(code,),
        parameters={
            "field_list": fields,
            "report_type": args.report_type,
            "max_rows_per_security": args.max_rows,
        },
    )
    collector = TQCenterFinancialDataCollector(initialize_path=args.initialize_path)
    rows = list(collector.collect(request))
    result = {
        "source": "tqcenter",
        "endpoint": "get_financial_data",
        "security_code": code,
        "requested_fields": fields,
        "report_type": args.report_type,
        "requested_start_date": start.isoformat(),
        "requested_end_date": end.isoformat(),
        "row_count": len(rows),
        "rows": rows,
        "pit_note": (
            "announce_time mode filters by announcement date and preserves tag_time; "
            "available_at remains date-granular until publication-time semantics are verified."
        ),
        "null_semantics": "provider documents empty values as zero; raw zero values are not converted to NULL",
        "unit_status": "raw_metric_values_preserved; metric-specific unit mapping not yet normalized",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
