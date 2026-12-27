#!/usr/bin/env python3
"""Validate Qlib CSV and invoke the official Qlib dump_bin converter."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_qlib_csv_inputs(csv_dir: Path) -> dict:
    """Validate every CSV row and, when present, its export manifest hashes."""
    import csv
    import re
    from decimal import Decimal, InvalidOperation

    if not csv_dir.is_dir():
        raise ValueError(f"CSV directory does not exist: {csv_dir}")
    paths = sorted(csv_dir.glob("*.csv"))
    if not paths:
        raise ValueError("CSV directory must contain per-instrument .csv files")

    required = ("date", "open", "high", "low", "close", "volume", "money", "factor")
    instruments, total_rows, all_dates, file_audits = set(), 0, set(), []
    for path in paths:
        symbol = path.stem
        if not re.fullmatch(r"(?:SH|SZ|BJ)\d{6}", symbol):
            raise ValueError(f"invalid Qlib CN instrument filename: {path.name}")
        if symbol in instruments:
            raise ValueError(f"duplicate Qlib instrument: {symbol}")
        instruments.add(symbol)
        previous_day, first_day, row_count = None, None, 0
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
                    raise ValueError(f"{path.name}:{line_number} dates must be strictly increasing and unique")
                if first_day is None:
                    first_day = day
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
        file_audits.append({
            "symbol": symbol, "file": path.name, "row_count": row_count,
            "first_date": first_day.isoformat(), "last_date": previous_day.isoformat(),
            "sha256": _sha256(path),
        })

    audit = {
        "instrument_count": len(instruments), "row_count": total_rows,
        "calendar_date_count": len(all_dates),
        "start_date": min(all_dates).isoformat(), "end_date": max(all_dates).isoformat(),
        "calendar_dates": sorted(day.isoformat() for day in all_dates),
        "instruments": sorted(instruments), "files": file_audits,
    }
    manifest_path = csv_dir / "qlib_export_manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("format") != "qlib_csv":
            raise ValueError("Qlib export manifest format is invalid")
        if manifest.get("symbols") != audit["instrument_count"] or manifest.get("rows") != total_rows:
            raise ValueError("Qlib export manifest counts do not match CSV inputs")
        if manifest.get("start_date") != audit["start_date"] or manifest.get("end_date") != audit["end_date"]:
            raise ValueError("Qlib export manifest date range does not match CSV inputs")
        declared = {item.get("symbol"): item for item in manifest.get("files", []) if isinstance(item, dict)}
        actual = {item["symbol"]: item for item in file_audits}
        if set(declared) != set(actual):
            raise ValueError("Qlib export manifest instruments do not match CSV inputs")
        for symbol, item in actual.items():
            expected = declared[symbol]
            if expected.get("file") != item["file"] or expected.get("row_count") != item["row_count"] or expected.get("sha256") != item["sha256"]:
                raise ValueError(f"Qlib export manifest integrity check failed for {symbol}")
        audit["export_manifest_sha256"] = _sha256(manifest_path)
        audit["export_code_version"] = manifest.get("code_version", "unknown")
        audit["price_mode"] = manifest.get("price_mode")
    return audit


def validate_qlib_bin_outputs(qlib_dir: Path, input_audit: dict) -> dict:
    """Check Qlib calendar, instrument universe, and all expected daily feature files."""
    calendar = qlib_dir / "calendars" / "day.txt"
    instruments = qlib_dir / "instruments" / "all.txt"
    features = qlib_dir / "features"
    if not calendar.is_file() or not instruments.is_file() or not features.is_dir():
        raise RuntimeError("Qlib conversion finished without required calendar/instruments/features outputs")

    calendar_dates = [line.strip() for line in calendar.read_text(encoding="utf-8").splitlines() if line.strip()]
    try:
        parsed_calendar = [date.fromisoformat(item) for item in calendar_dates]
    except ValueError as exc:
        raise RuntimeError("Qlib day calendar contains a non-ISO date") from exc
    if not parsed_calendar or parsed_calendar != sorted(set(parsed_calendar)):
        raise RuntimeError("Qlib day calendar must be non-empty, sorted and unique")
    expected_dates = input_audit.get("calendar_dates")
    if expected_dates is not None and calendar_dates != expected_dates:
        raise RuntimeError("Qlib day calendar does not match the union of CSV input dates")

    instrument_lines = [line.strip() for line in instruments.read_text(encoding="utf-8").splitlines() if line.strip()]
    instrument_ranges = {}
    for line in instrument_lines:
        parts = line.split()
        if len(parts) != 3 or parts[0] in instrument_ranges:
            raise RuntimeError(f"Qlib all.txt contains an invalid or duplicate instrument interval: {line!r}")
        instrument_ranges[parts[0]] = (parts[1], parts[2])
    declared_instruments = set(instrument_ranges)
    expected_instruments = set(input_audit["instruments"])
    details = {item["symbol"]: item for item in input_audit["files"]}
    calendar_index = {day: index for index, day in enumerate(calendar_dates)}
    for symbol, detail in details.items():
        expected_range = (detail["first_date"], detail["last_date"])
        if instrument_ranges.get(symbol) != expected_range:
            raise RuntimeError(
                f"Qlib instrument interval mismatch for {symbol}: "
                f"expected={expected_range}, actual={instrument_ranges.get(symbol)}"
            )
        if detail["first_date"] not in calendar_index:
            raise RuntimeError(f"Qlib first date is absent from calendar for {symbol}")
    if declared_instruments != expected_instruments:
        raise RuntimeError(
            "Qlib all.txt instruments do not match CSV inputs: "
            f"missing={sorted(expected_instruments - declared_instruments)}, "
            f"unexpected={sorted(declared_instruments - expected_instruments)}"
        )

    # Official Qlib dump_bin writes instruments/all.txt in uppercase but feature
    # directories in lowercase. Accept either casing while rejecting duplicates.
    actual_instruments = {path.name for path in features.iterdir() if path.is_dir()}
    normalized_directories = {}
    for name in sorted(actual_instruments):
        canonical = name.upper()
        if canonical in normalized_directories:
            raise RuntimeError(f"Qlib duplicate feature instrument directory for {canonical}")
        normalized_directories[canonical] = name
    if set(normalized_directories) != expected_instruments:
        raise RuntimeError(
            "Qlib feature instrument directories do not match CSV inputs: "
            f"missing={sorted(expected_instruments - set(normalized_directories))}, "
            f"unexpected={sorted(set(normalized_directories) - expected_instruments)}"
        )
    # Official Qlib dump_bin writes feature files without the "$" expression prefix.
    expected_names = {f"{name}.day.bin" for name in ("open", "high", "low", "close", "volume", "money", "factor")}
    output_files = []
    for instrument in sorted(expected_instruments):
        paths = sorted((features / normalized_directories[instrument]).glob("*.day.bin"))
        actual_names = {path.name for path in paths}
        if actual_names != expected_names:
            raise RuntimeError(
                f"Qlib feature set mismatch for {instrument}: "
                f"missing={sorted(expected_names - actual_names)}, unexpected={sorted(actual_names - expected_names)}"
            )
        for path in paths:
            expected_size = (details[instrument]["row_count"] + 1) * 4
            if path.stat().st_size != expected_size:
                raise RuntimeError(
                    f"Qlib feature binary row count mismatch for {path}: "
                    f"expected {expected_size} bytes, got {path.stat().st_size}"
                )
            with path.open("rb") as stream:
                start_index = struct.unpack("<f", stream.read(4))[0]
            expected_start_index = float(calendar_index[details[instrument]["first_date"]])
            if not math.isfinite(start_index) or start_index != expected_start_index:
                raise RuntimeError(
                    f"Qlib feature binary start index mismatch for {path}: "
                    f"expected {expected_start_index}, got {start_index}"
                )
            output_files.append({"file": str(path.relative_to(qlib_dir)), "size_bytes": path.stat().st_size, "sha256": _sha256(path)})

    expected_count = len(expected_instruments) * len(expected_names)
    if len(output_files) != expected_count:
        raise RuntimeError(f"Qlib feature binary count mismatch: expected {expected_count}, got {len(output_files)}")
    return {
        "calendar_rows": len(calendar_dates), "instrument_rows": len(instrument_lines),
        "feature_bin_count": len(output_files), "feature_files": output_files,
        "calendar_sha256": _sha256(calendar), "instruments_sha256": _sha256(instruments),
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
    except (OSError, ValueError, json.JSONDecodeError) as exc:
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

    output_audit = validate_qlib_bin_outputs(args.qlib_dir, input_audit)
    report = {
        "status": "completed", "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_audit": input_audit, "output_audit": output_audit,
        "qlib_root": str(args.qlib_root.resolve()),
        "csv_dir": str(args.csv_dir.resolve()), "qlib_dir": str(args.qlib_dir.resolve()),
        "converter": str(converter.resolve()),
    }
    (args.qlib_dir / "asharedata_conversion_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
