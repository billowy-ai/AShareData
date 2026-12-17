#!/usr/bin/env python3
"""Validate normalized A-share security lifecycle datasets."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "st"
MASTER = DATA / "normalized" / "security_master.csv"
EVENTS = DATA / "normalized" / "delisting_events.csv"


def validate() -> dict:
    if not MASTER.exists():
        raise FileNotFoundError(f"Missing {MASTER}; run collect_security_lifecycle.py first")
    df = pd.read_csv(MASTER, dtype=str).fillna("")
    required = {"code", "name", "exchange", "list_date", "delist_date", "list_status", "delist_reason", "source"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"security_master missing columns: {missing}")

    duplicate_codes = int(df["code"].duplicated().sum())
    missing_codes = int(df["code"].str.strip().eq("").sum())
    invalid_list_dates = 0
    invalid_delist_dates = 0
    inverted_lifecycle = 0
    for row in df.itertuples(index=False):
        list_date = getattr(row, "list_date")
        delist_date = getattr(row, "delist_date")
        try:
            listed = datetime.strptime(list_date, "%Y-%m-%d").date() if list_date else None
        except ValueError:
            invalid_list_dates += 1
            listed = None
        try:
            delisted = datetime.strptime(delist_date, "%Y-%m-%d").date() if delist_date else None
        except ValueError:
            invalid_delist_dates += 1
            delisted = None
        if listed and delisted and delisted < listed:
            inverted_lifecycle += 1

    events_rows = 0
    event_duplicate_keys = 0
    if EVENTS.exists():
        events = pd.read_csv(EVENTS, dtype=str).fillna("")
        events_rows = len(events)
        if {"code", "event_type", "delist_date"}.issubset(events.columns):
            event_duplicate_keys = int(events.duplicated(subset=["code", "event_type", "delist_date"]).sum())

    report = {
        "dataset": "A-share security lifecycle",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "security_master_rows": int(len(df)),
        "distinct_securities": int(df["code"].nunique()),
        "listed": int((df["list_status"] == "listed").sum()),
        "delisted": int((df["list_status"] == "delisted").sum()),
        "with_list_date": int(df["list_date"].ne("").sum()),
        "with_delist_date": int(df["delist_date"].ne("").sum()),
        "with_delist_reason": int(df["delist_reason"].ne("").sum()),
        "rows_by_exchange": df.groupby("exchange").size().to_dict(),
        "duplicate_codes": duplicate_codes,
        "missing_codes": missing_codes,
        "invalid_list_dates": invalid_list_dates,
        "invalid_delist_dates": invalid_delist_dates,
        "inverted_lifecycle": inverted_lifecycle,
        "delisting_event_rows": events_rows,
        "duplicate_delisting_event_keys": event_duplicate_keys,
    }
    report["passed"] = (
        len(df) > 0 and duplicate_codes == 0 and missing_codes == 0
        and invalid_list_dates == 0 and invalid_delist_dates == 0
        and inverted_lifecycle == 0 and event_duplicate_keys == 0
    )
    out = DATA / "quality_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    report = validate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())
