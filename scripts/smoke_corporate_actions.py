"""Bounded live smoke for one-security corporate-action discovery.

This script is intended for an explicitly triggered GitHub Actions run or local
verification. It never enumerates securities and never writes collected data.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from typing import Any

from ashare_data.collection.corporate_actions import (
    fetch_akshare_dividend_history,
    fetch_baostock_dividend_year,
)


_CODE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("akshare", "baostock"), required=True)
    parser.add_argument("--security-code", required=True)
    parser.add_argument("--year", type=int, help="Required for BaoStock annual query")
    args = parser.parse_args()
    if not _CODE.fullmatch(args.security_code):
        parser.error("--security-code must be one code in NNNNNN.SH/SZ/BJ format")
    if args.source == "baostock" and args.year is None:
        parser.error("--year is required for BaoStock (the provider endpoint is annual)")
    if args.source == "akshare" and args.year is not None:
        parser.error("--year is not supported by the CNINFO history endpoint")
    if args.year is not None and not 1990 <= args.year <= date.today().year:
        parser.error("--year must be between 1990 and the current year")
    return args


def main() -> int:
    args = parse_args()
    if args.source == "akshare":
        rows = fetch_akshare_dividend_history(args.security_code)
        endpoint = "stock_dividend_cninfo"
    else:
        rows = fetch_baostock_dividend_year(args.security_code, args.year)
        endpoint = "query_dividend_data"
    # Do not print source payloads: report only bounded request metadata and shape.
    fields = sorted({key for row in rows for key in row})
    payload_fields = sorted({
        key
        for row in rows
        for key in (row.get("source_payload") or row).keys()
        if isinstance(row.get("source_payload") or row, dict)
    })
    print(json.dumps({
        "status": "success",
        "source": args.source,
        "endpoint": endpoint,
        "security_code": args.security_code,
        "year": args.year,
        "rows": len(rows),
        "record_fields": fields,
        "source_payload_fields": payload_fields,
        "data_written": False,
        "scope": "one security only",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
