"""Run one strictly bounded manual real-data smoke and write a D2 evidence package."""
from __future__ import annotations

import argparse
import json
from datetime import date

from ashare_data.smoke import run_bounded_real_data_smoke


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-id", required=True,
                        choices=("RT-007", "RT-008", "RT-017", "RT-018", "RT-032", "RT-033", "RT-038", "RT-039", "RT-051", "RT-052"))
    parser.add_argument("--start-date", type=date.fromisoformat)
    parser.add_argument("--end-date", type=date.fromisoformat)
    parser.add_argument("--security-code", help="Required for RT-017 / RT-018; exactly one security")
    parser.add_argument("--index-code", help="Required for RT-032/033/038/039; exactly one index")
    parser.add_argument("--snapshot-date", type=date.fromisoformat,
                        help="Required for RT-038/039; current-only AKShare snapshot must use today")
    parser.add_argument("--year", type=int, help="Required for RT-051; one security and one year")
    parser.add_argument("--year-type", choices=("report", "operate"), default="operate")
    parser.add_argument("--ex-date", type=date.fromisoformat, help="Required for RT-052; one known ex-date")
    parser.add_argument("--indicator", choices=("分红", "配股"), default="分红")
    parser.add_argument("--max-rows", type=int, default=10)
    parser.add_argument("--output-dir", default="metadata/real_data_smoke")
    args = parser.parse_args()
    if args.test_id in {"RT-038", "RT-039"}:
        if args.snapshot_date is None:
            parser.error("--snapshot-date is required for RT-038 / RT-039")
        start_date = end_date = args.snapshot_date
    elif args.test_id == "RT-051":
        if args.year is None:
            parser.error("--year is required for RT-051")
        start_date, end_date = date(args.year, 1, 1), date(args.year, 12, 31)
    elif args.test_id == "RT-052":
        if args.ex_date is None:
            parser.error("--ex-date is required for RT-052")
        start_date = end_date = args.ex_date
    else:
        if args.start_date is None or args.end_date is None:
            parser.error("--start-date and --end-date are required for this RT ID")
        start_date, end_date = args.start_date, args.end_date
    report = run_bounded_real_data_smoke(
        test_id=args.test_id, start_date=start_date, end_date=end_date,
        security_code=args.security_code, index_code=args.index_code,
        snapshot_date=args.snapshot_date, year=args.year, year_type=args.year_type,
        ex_date=args.ex_date, indicator=args.indicator,
        max_rows=args.max_rows, output_dir=args.output_dir,
    )
    print(json.dumps({
        "test_id": report["test_id"], "status": report["status"],
        "provider": report["provider"], "api": report["api"],
        "raw_rows": report["raw_row_count"], "normalized_rows": report["normalized_row_count"],
        "evidence_path": report["evidence_path"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
