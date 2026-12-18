"""Windows-local, bounded TQCenter corporate-action mapping smoke.

Run inside the installed TQCenter Python environment. This script queries one
security and an explicit date range, prints a small value sample, and writes no
Parquet, manifest, catalog, or source data.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from decimal import Decimal

from ashare_data.collection.corporate_actions import fetch_tqcenter_dividend_factors
from ashare_data.corporate_actions_mapping import map_tqcenter_dividend_rows


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from exc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-code", required=True, help="One code, e.g. 600000.SH")
    parser.add_argument("--start-date", required=True, type=_date)
    parser.add_argument("--end-date", required=True, type=_date)
    args = parser.parse_args()
    if args.start_date > args.end_date:
        parser.error("--start-date must not be later than --end-date")
    if "." not in args.security_code:
        parser.error("--security-code must include exchange suffix")
    return args


def _json_value(value):
    if isinstance(value, (date, Decimal)):
        return str(value)
    return value


def main() -> int:
    args = parse_args()
    try:
        from tqcenter import tq
    except ImportError as exc:
        raise SystemExit("Run this script inside the Windows TQCenter Python environment") from exc

    tq.initialize(__file__)
    rows = fetch_tqcenter_dividend_factors(
        tq.get_divid_factors, args.security_code, args.start_date, args.end_date
    )
    type_counts = Counter(
        str((row.get("source_payload") or {}).get("Type", "missing"))
        for row in rows
    )
    mapped = map_tqcenter_dividend_rows(rows)
    sample = [{
        key: _json_value(row.get(key))
        for key in (
            "ex_date", "action_type", "cash_dividend_per_share",
            "share_bonus_ratio", "rights_issue_ratio", "rights_issue_price",
        )
    } for row in mapped[:10]]
    result = {
        "status": "success",
        "source": "tqcenter",
        "endpoint": "get_divid_factors",
        "security_code": args.security_code,
        "start_date": args.start_date.isoformat(),
        "end_date": args.end_date.isoformat(),
        "raw_rows": len(rows),
        "type_counts": dict(type_counts),
        "type_1_normalized_rows": len(mapped),
        "raw_only_unmapped_rows": len(rows) - len(mapped),
        "sample_normalized_rows": sample,
        "data_written": False,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
