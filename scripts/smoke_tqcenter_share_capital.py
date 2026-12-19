"""Manual one-security TQCenter share-capital smoke; never used by automatic CI."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.share_capital import TQCenterShareCapitalCollector


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect a bounded raw TQCenter share-capital sample on Windows."
    )
    parser.add_argument("--security-code", required=True)
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--max-rows", type=int, default=100)
    parser.add_argument("--initialize-path", default=str(Path(__file__).resolve()))
    args = parser.parse_args()

    code = args.security_code.strip().upper()
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if (end - start).days > 30:
        raise SystemExit("manual smoke is limited to at most 31 calendar days")
    if args.max_rows < 1 or args.max_rows > 1000:
        raise SystemExit("--max-rows must be between 1 and 1000")

    request = CollectionRequest(
        "tqcenter", "share_capital_raw",
        f"tq-share-capital-smoke-{code.replace('.', '-')}-{start:%Y%m%d}",
        start_date=start, end_date=end, security_codes=(code,),
        parameters={"query_mode": "range", "max_rows": args.max_rows},
    )
    collector = TQCenterShareCapitalCollector(initialize_path=args.initialize_path)
    rows = list(collector.collect(request))
    result = {
        "source": "tqcenter",
        "endpoint": "get_gb_info_by_date",
        "security_code": code,
        "requested_start_date": start.isoformat(),
        "requested_end_date": end.isoformat(),
        "row_count": len(rows),
        "rows": rows,
        "unit_status": "unverified_raw_provider_values",
        "historical_coverage_status": "not_verified",
        "interpretation": (
            "Zgb/Ltgb are preserved as provider values; do not assume units or "
            "treat repeated daily values as daily share-capital events."
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
