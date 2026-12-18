"""Audit normalized daily-bar Parquet files from multiple providers.

Example:
  python scripts/reconcile_daily_bars.py \
    --input baostock=data/normalized/market/stock_daily/baostock/run.parquet \
    --input akshare=data/normalized/market/stock_daily/akshare/run.parquet \
    --output reports/daily-bars-reconciliation.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources


def _parse_input(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise ValueError("each --input must use source_id=parquet_path")
    source_id, raw_path = value.split("=", 1)
    if source_id not in {"baostock", "akshare", "tqcenter"} or not raw_path:
        raise ValueError("input source must be baostock, akshare, or tqcenter with a path")
    return source_id, Path(raw_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare normalized unadjusted stock_daily Parquet files without auto-resolving conflicts."
    )
    parser.add_argument(
        "--input", action="append", required=True, metavar="SOURCE=PARQUET",
        help="Repeat once per source; inputs must already be normalized to share/CNY units.",
    )
    parser.add_argument("--output", required=True, help="JSON reconciliation report path")
    args = parser.parse_args()

    inputs = [_parse_input(value) for value in args.input]
    if len({source for source, _ in inputs}) != len(inputs):
        raise SystemExit("each source may be supplied only once")
    source_rows = {}
    for source, path in inputs:
        if not path.is_file():
            raise SystemExit(f"input Parquet does not exist: {path}")
        source_rows[source] = pq.read_table(path).to_pylist()

    report = reconcile_stock_daily_sources(source_rows)
    counts = {
        status: sum(item["comparison_status"] == status for item in report)
        for status in ("matched", "mismatch", "single_source")
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps({"counts": counts, "row_count": len(report), "rows": report},
                   ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "input_sources": [source for source, _ in inputs],
        "row_count": len(report),
        "counts": counts,
        "output": str(output.resolve()),
    }, ensure_ascii=False, indent=2))
    if counts["mismatch"]:
        raise SystemExit("daily-bars source reconciliation found conflicts; inspect the report")


if __name__ == "__main__":
    main()
