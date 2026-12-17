#!/usr/bin/env python3
"""Collect free A-share ST and delisting data into data/st/."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "st"
RAW_BS = DATA_DIR / "raw" / "baostock"
RAW_AK = DATA_DIR / "raw" / "akshare"
CACHE = DATA_DIR / ".cache" / "baostock"
NORMALIZED = DATA_DIR / "normalized"
LOG = logging.getLogger("st-collector")
DAILY_FIELDS = "date,code,isST"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_dirs() -> None:
    for path in (RAW_BS, RAW_AK, CACHE, NORMALIZED):
        path.mkdir(parents=True, exist_ok=True)


def resultset_to_frame(result: Any) -> pd.DataFrame:
    if getattr(result, "error_code", "0") != "0":
        raise RuntimeError(
            f"BaoStock query failed: {getattr(result, 'error_code', '?')} "
            f"{getattr(result, 'error_msg', '')}"
        )
    rows = []
    while result.next():
        rows.append(result.get_row_data())
    return pd.DataFrame(rows, columns=result.fields)


def safe_write_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(tmp, index=False, encoding="utf-8")
    os.replace(tmp, path)


def code_to_filename(code: str) -> str:
    return code.replace(".", "_") + ".csv.gz"


def normalize_is_st(value: Any) -> str:
    """Return 1, 0, or blank (unknown); never infer false from missing."""
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip()
    if text in {"1", "1.0", "true", "True", "是"}:
        return "1"
    if text in {"0", "0.0", "false", "False", "否"}:
        return "0"
    return ""


def merge_daily_cache() -> int:
    target = NORMALIZED / "daily_status.csv.gz"
    tmp = target.with_suffix(".csv.gz.tmp")
    files = sorted(CACHE.glob("*.csv.gz"))
    header = ["trade_date", "code", "is_st", "source", "collected_at"]
    count = 0
    with gzip.open(tmp, "wt", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=header)
        writer.writeheader()
        for path in files:
            with gzip.open(path, "rt", newline="", encoding="utf-8") as src:
                for row in csv.DictReader(src):
                    writer.writerow({key: row.get(key, "") for key in header})
                    count += 1
    os.replace(tmp, target)
    LOG.info("Merged %s daily rows from %s security cache files", count, len(files))
    return count


def collect_baostock(start_date: str, end_date: str, resume: bool = True, max_symbols: int | None = None) -> dict[str, Any]:
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("Install BaoStock: pip install baostock") from exc

    login = bs.login()
    if getattr(login, "error_code", "0") != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_msg}")

    stats: dict[str, Any] = {
        "source": "baostock", "start_date": start_date, "end_date": end_date,
        "symbols_available": 0, "symbols_total": 0, "symbols_downloaded": 0, "symbols_skipped": 0,
        "daily_rows": 0, "errors": [], "collected_at": now_utc(),
    }
    try:
        basic = resultset_to_frame(bs.query_stock_basic())
        if basic.empty:
            raise RuntimeError("BaoStock query_stock_basic returned no securities")
        safe_write_csv(basic, RAW_BS / "stock_basic.csv")
        stocks = basic[basic["type"].astype(str) == "1"].copy()
        stocks["code"] = stocks["code"].astype(str)
        stats["symbols_available"] = int(len(stocks))
        if max_symbols is not None:
            if max_symbols < 1:
                raise ValueError("--max-symbols must be >= 1 when specified")
            stocks = stocks.head(max_symbols)
        stats["symbols_total"] = int(len(stocks))
        LOG.info("BaoStock target: %s securities (available: %s)", stats["symbols_total"], stats["symbols_available"])

        for row in stocks.to_dict("records"):
            code = str(row.get("code", "")).strip()
            if not code:
                continue
            cache_file = CACHE / code_to_filename(code)
            if resume and cache_file.exists() and cache_file.stat().st_size > 30:
                stats["symbols_skipped"] += 1
                continue

            ipo = str(row.get("ipoDate") or "").strip()
            out_date = str(row.get("outDate") or "").strip()
            query_start = max(start_date, ipo) if ipo else start_date
            query_end = min(end_date, out_date) if out_date else end_date
            if query_start > query_end:
                continue

            error = None
            for attempt in range(3):
                try:
                    rs = bs.query_history_k_data_plus(
                        code, DAILY_FIELDS, start_date=query_start, end_date=query_end,
                        frequency="d", adjustflag="3",
                    )
                    frame = resultset_to_frame(rs)
                    if not frame.empty:
                        frame["is_st"] = frame["isST"].map(normalize_is_st)
                        frame = frame.rename(columns={"date": "trade_date"})
                        frame = frame[["trade_date", "code", "is_st"]]
                        frame["source"] = "baostock"
                        frame["collected_at"] = stats["collected_at"]
                    else:
                        frame = pd.DataFrame(columns=[
                            "trade_date", "code", "is_st", "source", "collected_at"
                        ])
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    tmp = cache_file.with_suffix(".tmp")
                    frame.to_csv(tmp, index=False, compression="gzip", encoding="utf-8")
                    os.replace(tmp, cache_file)
                    stats["symbols_downloaded"] += 1
                    stats["daily_rows"] += int(len(frame))
                    error = None
                    break
                except Exception as exc:
                    error = str(exc)
                    time.sleep(attempt + 1)
            if error:
                stats["errors"].append({"code": code, "error": error})
                LOG.warning("BaoStock failed for %s: %s", code, error)
            processed = stats["symbols_downloaded"] + stats["symbols_skipped"]
            if processed and processed % 50 == 0:
                LOG.info("BaoStock progress: %s/%s securities", processed, stats["symbols_total"])
            time.sleep(0.15)

        delisted = basic.copy()
        delisted = delisted[
            (delisted["type"].astype(str) == "1")
            & (delisted["status"].astype(str) == "0")
            & (delisted["outDate"].fillna("").astype(str).str.len() > 0)
        ].copy()
        delisted["source"] = "baostock"
        delisted["collected_at"] = stats["collected_at"]
        safe_write_csv(delisted, NORMALIZED / "delisted_baostock.csv")
        stats["daily_rows"] = merge_daily_cache()
    finally:
        bs.logout()
    return stats


def find_akshare_function(ak: Any, candidates: Iterable[str]):
    for name in candidates:
        fn = getattr(ak, name, None)
        if callable(fn):
            return name, fn
    return None, None


def collect_akshare() -> dict[str, Any]:
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("Install AKShare: pip install akshare") from exc

    stats: dict[str, Any] = {
        "source": "akshare", "collected_at": now_utc(), "datasets": {}, "warnings": [],
    }
    specs = {
        "current_st": ("stock_zh_a_st_em",),
        "delisted_board": ("stock_zh_a_stop_em", "stock_staq_net_stop"),
        "delisted_sh": ("stock_info_sh_delist",),
        "delisted_sz": ("stock_info_sz_delist",),
    }
    for dataset, candidates in specs.items():
        name, fn = find_akshare_function(ak, candidates)
        if fn is None:
            warning = f"{dataset}: unavailable AKShare function(s): {', '.join(candidates)}"
            stats["warnings"].append(warning)
            LOG.warning(warning)
            continue
        try:
            frame = fn()
            if not isinstance(frame, pd.DataFrame):
                frame = pd.DataFrame(frame)
            frame["source"] = f"akshare.{name}"
            frame["collected_at"] = stats["collected_at"]
            safe_write_csv(frame, RAW_AK / f"{dataset}.csv")
            stats["datasets"][dataset] = {"function": name, "rows": int(len(frame))}
        except Exception as exc:
            warning = f"{dataset} ({name}) failed: {exc}"
            stats["warnings"].append(warning)
            LOG.exception(warning)

    raw_current = RAW_AK / "current_st.csv"
    if raw_current.exists():
        current = pd.read_csv(raw_current, dtype=str).fillna("")
        code_col = next((c for c in ("代码", "证券代码", "股票代码", "code") if c in current), None)
        name_col = next((c for c in ("名称", "证券简称", "股票简称", "name", "code_name") if c in current), None)
        normalized = pd.DataFrame({
            "code": current[code_col] if code_col else pd.Series([""] * len(current)),
            "name": current[name_col] if name_col else pd.Series([""] * len(current)),
            "source": current["source"] if "source" in current else "akshare.stock_zh_a_st_em",
            "collected_at": current["collected_at"] if "collected_at" in current else stats["collected_at"],
        })
        safe_write_csv(normalized, NORMALIZED / "current_st.csv")
    return stats


def write_manifest(results: list[dict[str, Any]], start_date: str, end_date: str) -> None:
    manifest = {
        "dataset": "A-share ST and delisting", "schema_version": "1.0",
        "start_date": start_date, "end_date": end_date, "generated_at": now_utc(),
        "results": results,
        "limitations": [
            "Daily ST history reflects BaoStock isST values; blank values remain unknown.",
            "BaoStock outDate is a delisting date, not a delisting reason.",
            "AKShare exchange/delisting interfaces may change or become unavailable.",
            "ST implementation/removal announcement events are not inferred from current ST membership.",
            "Full-market completeness is not asserted until coverage validation passes.",
        ],
    }
    path = DATA_DIR / "manifest.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default="1990-01-01")
    parser.add_argument("--end-date", default=datetime.now().date().isoformat())
    parser.add_argument("--providers", default="baostock,akshare")
    parser.add_argument("--max-symbols", type=int, default=None, help="Limit BaoStock collection to the first N securities (omit for full collection)")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if args.start_date > args.end_date:
        raise SystemExit("--start-date must be <= --end-date")
    ensure_dirs()
    selected = {part.strip().lower() for part in args.providers.split(",") if part.strip()}
    unknown = selected - {"baostock", "akshare"}
    if unknown:
        raise SystemExit(f"Unknown providers: {', '.join(sorted(unknown))}")
    results = []
    if "baostock" in selected:
        results.append(collect_baostock(args.start_date, args.end_date, resume=not args.no_resume, max_symbols=args.max_symbols))
    if "akshare" in selected:
        results.append(collect_akshare())
    write_manifest(results, args.start_date, args.end_date)
    print(json.dumps({"data_dir": str(DATA_DIR), "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
