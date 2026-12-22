#!/usr/bin/env python3
"""Run the official Qlib dump_bin converter on an exported CSV directory."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def validate_qlib_csv_inputs(csv_dir: Path) -> dict:
    """Validate exported per-instrument CSVs before invoking Qlib's converter."""
    import csv
    import math
    import re
    from datetime import date
    from decimal import Decimal, InvalidOperation

    if not csv_dir.is_dir():
        raise ValueError(f"CSV directory does not exist: {csv_dir}")
    paths = sorted(csv_dir.glob("*.csv"))
    if not paths:
        raise ValueError("CSV directory must contain per-instrument .csv files")

    required = ("date", "open", "high", "low", "close", "volume", "money", "factor")
    instruments = set()
    total_rows = 0
    all_dates = set()
    for path in paths:
        symbol = path.stem
        if not re.fullmatch(r"(?:SH|SZ|BJ)\\d{6}", symbol):
            raise ValueError(f"invalid Qlib CN instrument filename: {path.name}")
        if symbol in instruments:
            raise ValueError(f"duplicate Qlib instrument: {symbol}")
        instruments.add(symbol)

        previous_day = None
        row_count = 0
        with path.open("r", newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != required:
                raise ValueError(f"{path.name} columns must be exactly {required}")
            for line_number, row in enumerate(reader, start=2):
                try:
                    day = date.fromisoformat(row["date"])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{path.name}:{line_number} has invalid ISO date") from exc
                if previous_day is not None and day <= previous_day:
                    raise ValueError(
                        f"{path.name}:{line_number} dates must be strictly increasing and unique"
                    )
                previous_day = day
                all_dates.add(day)
                values = {}
                for field in required[1:]:
                    raw = row.get(field)
                    if raw is None or not str(raw).strip():
                        raise ValueError(f"{path.name}:{line_number} missing {field}")
                    try:
                        value = Decimal(str(raw))
                    except (InvalidOperation, ValueError) as exc:
                        raise ValueError(f"{path.name}:{line_number} invalid {field}") from exc
                    if not value.is_finite():
                        raise ValueError(f"{path.name}:{line_number} non-finite {field}")
                    values[field] = value
                if any(values[field] <= 0 for field in ("open", "high", "low", "close")):
                    raise ValueError(f"{path.name}:{line_number} OHLC prices must be positive")
                if values["high"] < max(values["open"], values["close"], values["low"]):
                    raise ValueError(f"{path.name}:{line_number} high is below another OHLC value")
                if values["low"] > min(values["open"], values["close"], values["high"]):
                    raise ValueError(f"{path.name}:{line_number} low is above another OHLC value")
                if values["volume"] < 0 or values["money"] < 0:
                    raise ValueError(f"{path.name}:{line_number} volume/money cannot be negative")
                if values["factor"] <= 0:
                    raise ValueError(f"{path.name}:{line_number} factor must be positive")
                row_count += 1
        if row_count == 0:
            raise ValueError(f"{path.name} contains no data rows")
        total_rows += row_count

    return {
        "instrument_count": len(instruments),
        "row_count": total_rows,
        "calendar_date_count": len(all_dates),
        "start_date": min(all_dates).isoformat(),
        "end_date": max(all_dates).isoformat(),
        "instruments": sorted(instruments),
    }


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
    try:
        input_audit = validate_qlib_csv_inputs(args.csv_dir)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if args.qlib_dir.exists() and any(args.qlib_dir.iterdir()):
        raise SystemExit("Qlib output directory must be empty; use a versioned destination")
    args.qlib_dir.mkdir(parents=True, exist_ok=True)

    command = [
        args.python, str(converter), "dump_all",
        "--data_path", str(args.csv_dir.resolve()),
        "--qlib_dir", str(args.qlib_dir.resolve()),
        "--freq", "day", "--date_field_name", "date",
        "--file_suffix", ".csv",
        "--include_fields", "open,high,low,close,volume,money,factor",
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
    expected_instruments = set(input_audit["instruments"])
    actual_instruments = {path.name for path in features.iterdir() if path.is_dir()}
    if actual_instruments != expected_instruments:
        raise RuntimeError(
            "Qlib feature instrument directories do not match CSV inputs: "
            f"missing={sorted(expected_instruments - actual_instruments)}, "
            f"unexpected={sorted(actual_instruments - expected_instruments)}"
        )
    expected_feature_names = {f"${name}.day.bin" for name in ("open", "high", "low", "close", "volume", "money", "factor")}
    for instrument in sorted(expected_instruments):
        actual_names = {path.name for path in (features / instrument).glob("*.day.bin")}
        if actual_names != expected_feature_names:
            raise RuntimeError(
                f"Qlib feature set mismatch for {instrument}: "
                f"missing={sorted(expected_feature_names - actual_names)}, "
                f"unexpected={sorted(actual_names - expected_feature_names)}"
            )
    report = {
        "status": "completed",
        "input_audit": input_audit,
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
