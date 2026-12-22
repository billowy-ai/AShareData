#!/usr/bin/env python3
"""Run the official Qlib dump_bin converter on an exported CSV directory."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qlib-root", type=Path, required=True,
                        help="Local Microsoft Qlib checkout containing scripts/dump_bin.py")
    parser.add_argument("--csv-dir", type=Path, required=True)
    parser.add_argument("--qlib-dir", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    converter = args.qlib_root / "scripts" / "dump_bin.py"
    if not converter.is_file():
        raise SystemExit(f"Qlib dump_bin.py not found: {converter}")
    if not args.csv_dir.is_dir() or not list(args.csv_dir.glob("*.csv")):
        raise SystemExit("CSV directory must contain per-instrument .csv files")
    if args.qlib_dir.exists() and any(args.qlib_dir.iterdir()):
        raise SystemExit("Qlib output directory must be empty; use a versioned destination")
    args.qlib_dir.mkdir(parents=True, exist_ok=True)

    command = [
        args.python, str(converter), "dump_all",
        "--data_path", str(args.csv_dir.resolve()),
        "--qlib_dir", str(args.qlib_dir.resolve()),
        "--freq", "day", "--date_field_name", "date",
        "--file_suffix", ".csv",
        "--include_fields", "open,high,low,close,volume,amount,factor",
    ]
    completed = subprocess.run(command, check=False)
    if completed.returncode:
        raise SystemExit(completed.returncode)

    calendar = args.qlib_dir / "calendars" / "day.txt"
    instruments = args.qlib_dir / "instruments" / "all.txt"
    features = args.qlib_dir / "features"
    if not calendar.is_file() or not instruments.is_file() or not features.is_dir():
        raise RuntimeError("Qlib conversion finished without required calendar/instruments/features outputs")
    feature_files = list(features.rglob("*.day.bin"))
    if not feature_files:
        raise RuntimeError("Qlib conversion produced no daily feature .bin files")
    report = {
        "status": "completed",
        "qlib_root": str(args.qlib_root.resolve()),
        "csv_dir": str(args.csv_dir.resolve()),
        "qlib_dir": str(args.qlib_dir.resolve()),
        "converter": str(converter.resolve()),
        "feature_bin_count": len(feature_files),
        "calendar_rows": sum(1 for _ in calendar.open(encoding="utf-8")),
        "instrument_rows": sum(1 for _ in instruments.open(encoding="utf-8")),
    }
    (args.qlib_dir / "asharedata_conversion_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
