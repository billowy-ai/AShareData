"""Bounded live smoke check for BaoStock and AKShare market calendars.

This command only reads a short date window and prints a diagnostic summary.
It never writes RAW/NORMALIZED datasets or downloads a full historical calendar.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone

from ashare_data.calendar import reconcile_market_trade_calendar
from ashare_data.collection.calendar import (
    fetch_akshare_trading_dates,
    fetch_baostock_trade_calendar,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7, help="calendar-day window, 1..10")
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    if not 1 <= args.days <= 10:
        parser.error("--days must be between 1 and 10")
    start_date = args.end_date - timedelta(days=args.days - 1)
    collected_at = datetime.now(timezone.utc)

    # Both providers are explicitly bounded to this short date interval.
    bao_rows = fetch_baostock_trade_calendar(start_date, args.end_date)
    ak_rows = fetch_akshare_trading_dates(start_date, args.end_date)
    if not bao_rows:
        raise RuntimeError("BaoStock returned no calendar rows for the bounded live window")
    if not ak_rows:
        raise RuntimeError("AKShare returned no index trading dates for the bounded live window")

    rows, warnings = reconcile_market_trade_calendar(
        {"baostock": bao_rows, "akshare": ak_rows},
        market="CN",
        collected_at=collected_at,
        start_date=start_date,
        end_date=args.end_date,
    )
    if not rows:
        raise RuntimeError("calendar reconciliation produced no rows")

    bao_open = {r["calendar_date"] for r in bao_rows if str(r["is_trading_day"]) == "1"}
    ak_open = {r["calendar_date"] for r in ak_rows}
    summary = {
        "market": "CN",
        "window": {"start_date": start_date.isoformat(), "end_date": args.end_date.isoformat(), "calendar_days": args.days},
        "sources": {
            "baostock": {"rows": len(bao_rows), "open_days": len(bao_open)},
            "akshare_index_proxy": {"rows": len(ak_rows), "open_days": len(ak_open), "index_symbol": "000001"},
        },
        "normalized_rows": len(rows),
        "primary_supplementary_open_overlap": len(bao_open & ak_open),
        "primary_only_open_days": sorted(bao_open - ak_open),
        "supplementary_only_open_days": sorted(ak_open - bao_open),
        "conflict_warnings": warnings,
        "status": "warning" if warnings else "ok",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
