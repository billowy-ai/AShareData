#!/usr/bin/env python3
"""Collect A-share security lifecycle data (listing/delisting), not daily ST status."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "st"
RAW_BS = DATA / "raw" / "baostock"
RAW_AK = DATA / "raw" / "akshare"
NORMALIZED = DATA / "normalized"
LOG = logging.getLogger("lifecycle-collector")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(tmp, index=False, encoding="utf-8")
    os.replace(tmp, path)


def resultset_to_frame(result: Any) -> pd.DataFrame:
    if getattr(result, "error_code", "0") != "0":
        raise RuntimeError(f"BaoStock query failed: {getattr(result, 'error_code', '?')} {getattr(result, 'error_msg', '')}")
    rows = []
    while result.next():
        rows.append(result.get_row_data())
    return pd.DataFrame(rows, columns=result.fields)


def collect_baostock() -> tuple[pd.DataFrame, dict]:
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("Install BaoStock: pip install baostock") from exc
    login = bs.login()
    if getattr(login, "error_code", "0") != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_msg}")
    try:
        basic = resultset_to_frame(bs.query_stock_basic())
    finally:
        bs.logout()
    if basic.empty:
        raise RuntimeError("BaoStock returned an empty security master")
    write_csv(basic, RAW_BS / "stock_basic.csv")

    stocks = basic[basic["type"].astype(str) == "1"].copy()
    for col in ("code", "code_name", "ipoDate", "outDate", "status"):
        if col not in stocks.columns:
            stocks[col] = ""
    stocks = stocks.fillna("")
    code = stocks["code"].astype(str).str.strip()
    ipo = stocks["ipoDate"].astype(str).str.strip()
    out = stocks["outDate"].astype(str).str.strip()
    status = stocks["status"].astype(str).str.strip()
    exchange = code.str.split(".", n=1).str[0].str.lower()
    master = pd.DataFrame({
        "code": code,
        "name": stocks["code_name"].astype(str).str.strip(),
        "exchange": exchange,
        "list_date": ipo.where(ipo.ne(""), pd.NA),
        "delist_date": out.where(out.ne(""), pd.NA),
        "list_status": status.map({"1": "listed", "0": "delisted"}).fillna("unknown"),
        "security_type": "stock",
        "delist_reason": pd.NA,
        "source": "baostock.stock_basic",
        "collected_at": now_utc(),
    })
    master = master[master["code"].ne("")].drop_duplicates(subset=["code"], keep="last")
    events = master[master["delist_date"].notna()][["code", "name", "exchange", "delist_date", "delist_reason", "source", "collected_at"]].copy()
    events.insert(0, "event_type", "delisting")
    stats = {
        "source": "baostock",
        "securities": int(len(master)),
        "listed": int((master["list_status"] == "listed").sum()),
        "delisted": int((master["list_status"] == "delisted").sum()),
        "with_list_date": int(master["list_date"].notna().sum()),
        "with_delist_date": int(master["delist_date"].notna().sum()),
    }
    return master, {"events": events, "stats": stats}


def collect_akshare_delisting() -> dict:
    """Preserve exchange datasets as raw evidence; schemas vary by AKShare release."""
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("Install AKShare: pip install akshare") from exc
    specs = {
        "delisted_sh": ("stock_info_sh_delist",),
        "delisted_sz": ("stock_info_sz_delist",),
    }
    result = {"source": "akshare", "datasets": {}, "warnings": []}
    for dataset, candidates in specs.items():
        fn = next((getattr(ak, name, None) for name in candidates if callable(getattr(ak, name, None))), None)
        if fn is None:
            result["warnings"].append(f"{dataset}: no supported function found")
            continue
        try:
            frame = fn()
            if not isinstance(frame, pd.DataFrame):
                frame = pd.DataFrame(frame)
            frame["source"] = f"akshare.{candidates[0]}"
            frame["collected_at"] = now_utc()
            write_csv(frame, RAW_AK / f"{dataset}.csv")
            result["datasets"][dataset] = {"rows": int(len(frame)), "function": candidates[0]}
        except Exception as exc:
            warning = f"{dataset} failed: {type(exc).__name__}: {exc}"
            result["warnings"].append(warning)
            LOG.warning(warning)
    return result


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", default="baostock,akshare")
    parser.add_argument("--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level), format="%(asctime)s %(levelname)s %(message)s")
    selected = {x.strip().lower() for x in args.providers.split(",") if x.strip()}
    unknown = selected - {"baostock", "akshare"}
    if unknown:
        raise SystemExit(f"Unknown providers: {', '.join(sorted(unknown))}")
    for path in (RAW_BS, RAW_AK, NORMALIZED):
        path.mkdir(parents=True, exist_ok=True)

    results = []
    master = pd.DataFrame()
    event_frames = []
    if "baostock" in selected:
        master, payload = collect_baostock()
        event_frames.append(payload["events"])
        results.append(payload["stats"])
        write_csv(master, NORMALIZED / "security_master.csv")
    if "akshare" in selected:
        results.append(collect_akshare_delisting())

    if event_frames:
        events = pd.concat(event_frames, ignore_index=True)
        write_csv(events, NORMALIZED / "delisting_events.csv")
    manifest = {
        "dataset": "A-share security lifecycle",
        "schema_version": "2.0",
        "generated_at": now_utc(),
        "primary_dataset": "normalized/security_master.csv",
        "event_dataset": "normalized/delisting_events.csv",
        "results": results,
        "policy": {
            "daily_st_status": "deprecated_as_primary_dataset; existing archive retained unchanged",
            "listing_and_delisting_dates": "security lifecycle source of truth; blank delist_date means no delisting date supplied",
            "delist_reason": "only populated when supported by an explicit source field; never inferred from delist_date",
            "raw_exchange_delisting_files": "preserved as source evidence; field mapping requires schema-specific validation",
        },
        "limitations": [
            "BaoStock security basic coverage and historical completeness must be independently audited.",
            "BaoStock outDate provides a delisting date, not a delisting reason.",
            "AKShare exchange delisting interfaces may be unavailable or change schema.",
            "Historical ST effective periods are optional event data and are not part of the core lifecycle dataset.",
        ],
    }
    path = DATA / "manifest.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    print(json.dumps({"data_dir": str(DATA), "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
