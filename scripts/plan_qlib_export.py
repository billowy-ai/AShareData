#!/usr/bin/env python3
"""Create an immutable Qlib export plan before lifecycle/QFQ audit generation."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ashare_data.metadata import MetadataCatalog

try:
    from scripts.export_qlib_csv import _read_manifest_rows, _select_export_rows, _symbol
except ModuleNotFoundError:  # direct `python scripts/plan_qlib_export.py`
    from export_qlib_csv import _read_manifest_rows, _select_export_rows, _symbol


def build_export_plan(rows: list[dict], *, stock_daily_manifest_id: str,
                      start: date | None, end: date | None,
                      allow_conflicts: bool = False) -> dict:
    selected, export_start, export_end, conflict_count = _select_export_rows(
        rows, start, end, allow_conflicts=allow_conflicts,
    )
    grouped = {}
    seen = set()
    for row in selected:
        code, day = row["security_code"], row["trade_date"]
        key = (code, day)
        if key in seen:
            raise ValueError(f"duplicate preferred stock bar in Qlib export plan: {key}")
        seen.add(key)
        grouped.setdefault(_symbol(code), []).append(day)

    files = []
    for symbol, days in sorted(grouped.items()):
        days.sort()
        files.append({
            "symbol": symbol,
            "first_date": days[0].isoformat(),
            "last_date": days[-1].isoformat(),
            "row_count": len(days),
        })
    return {
        "format": "qlib_csv",
        "plan_version": "1.0.0",
        "plan_only": True,
        "stock_daily_manifest_id": stock_daily_manifest_id,
        "start_date": export_start.isoformat(),
        "end_date": export_end.isoformat(),
        "symbols": len(files),
        "rows": sum(item["row_count"] for item in files),
        "allow_conflict_rows": bool(allow_conflicts),
        "conflict_rows_in_export_range": conflict_count,
        "files": files,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-daily-manifest", required=True)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--allow-conflicts", action="store_true")
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    start = date.fromisoformat(args.start_date) if args.start_date else None
    end = date.fromisoformat(args.end_date) if args.end_date else None
    if start and end and start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.output.exists():
        raise SystemExit(f"export plan already exists; use a new versioned path: {args.output}")
    with MetadataCatalog(args.catalog_path) as catalog:
        rows = _read_manifest_rows(
            catalog, args.data_root, "stock_daily_preferred", args.stock_daily_manifest,
        )
    plan = build_export_plan(
        rows, stock_daily_manifest_id=args.stock_daily_manifest,
        start=start, end=end, allow_conflicts=args.allow_conflicts,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".tmp")
    temporary.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
