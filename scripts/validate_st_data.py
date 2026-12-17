#!/usr/bin/env python3
"""Validate normalized ST / delisting files and write a coverage report."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "st"
DAILY = DATA / "normalized" / "daily_status.csv.gz"


def validate() -> dict:
    if not DAILY.exists():
        raise FileNotFoundError(f"Missing {DAILY}; run scripts/collect_st_data.py first")

    db_path = DATA / ".cache" / "st_validation.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE seen (code TEXT NOT NULL, trade_date TEXT NOT NULL, PRIMARY KEY(code, trade_date))")

    years: Counter = Counter()
    exchanges: Counter = Counter()
    states: Counter = Counter()
    total = duplicates = invalid_dates = invalid_states = missing_codes = 0
    first_date = last_date = None

    try:
        with gzip.open(DAILY, "rt", newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            required = {"trade_date", "code", "is_st", "source", "collected_at"}
            if not required.issubset(set(reader.fieldnames or [])):
                raise ValueError(f"daily_status missing columns: {sorted(required - set(reader.fieldnames or []))}")
            for row in reader:
                total += 1
                code = (row.get("code") or "").strip()
                day = (row.get("trade_date") or "").strip()
                state = (row.get("is_st") or "").strip()
                if not code:
                    missing_codes += 1
                    continue
                try:
                    datetime.strptime(day, "%Y-%m-%d")
                except ValueError:
                    invalid_dates += 1
                    continue
                if state not in {"", "0", "1"}:
                    invalid_states += 1
                try:
                    conn.execute("INSERT INTO seen(code, trade_date) VALUES (?, ?)", (code, day))
                except sqlite3.IntegrityError:
                    duplicates += 1
                year = day[:4]
                years[year] += 1
                exchange = code.split(".", 1)[0] if "." in code else "unknown"
                exchanges[exchange] += 1
                states[state if state else "unknown"] += 1
                first_date = day if first_date is None or day < first_date else first_date
                last_date = day if last_date is None or day > last_date else last_date
        conn.commit()
    finally:
        conn.close()

    report = {
        "dataset": "A-share daily ST status",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": str(DAILY.relative_to(ROOT)),
        "rows": total,
        "distinct_securities": sum(1 for _ in (DATA / ".cache" / "unused")) if False else None,
        "first_date": first_date,
        "last_date": last_date,
        "duplicates": duplicates,
        "invalid_dates": invalid_dates,
        "invalid_states": invalid_states,
        "missing_codes": missing_codes,
        "rows_by_year": dict(sorted(years.items())),
        "rows_by_exchange": dict(sorted(exchanges.items())),
        "rows_by_is_st": dict(states),
    }
    # Count distinct securities without retaining all keys in memory.
    with sqlite3.connect(db_path) as conn2:
        report["distinct_securities"] = conn2.execute("SELECT COUNT(DISTINCT code) FROM seen").fetchone()[0]

    for name in ("current_st.csv", "delisted_baostock.csv"):
        path = DATA / "normalized" / name
        report[name] = {"exists": path.exists(), "rows": 0}
        if path.exists():
            with path.open("r", encoding="utf-8", newline="") as handle:
                report[name]["rows"] = max(sum(1 for _ in handle) - 1, 0)

    report["passed"] = (
        total > 0 and duplicates == 0 and invalid_dates == 0
        and invalid_states == 0 and missing_codes == 0
    )
    out = DATA / "quality_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when validation fails")
    args = parser.parse_args()
    report = validate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())
