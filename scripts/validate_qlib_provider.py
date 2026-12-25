#!/usr/bin/env python3
"""Read Qlib BIN data through Qlib DataProvider and compare it with source CSV."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

FIELDS = ("open", "high", "low", "close", "volume", "money", "factor")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_conversion_lineage(qlib_dir: Path, csv_dir: Path) -> dict:
    """Bind DataProvider readback to the exact CSV export and BIN conversion."""
    conversion_path = qlib_dir / "asharedata_conversion_manifest.json"
    export_path = csv_dir / "qlib_export_manifest.json"
    if not conversion_path.is_file() or not export_path.is_file():
        raise ValueError("Qlib conversion and CSV export manifests are both required for readback")
    conversion = json.loads(conversion_path.read_text(encoding="utf-8"))
    if conversion.get("status") != "completed":
        raise ValueError("Qlib conversion manifest is not marked completed")
    input_audit = conversion.get("input_audit") or {}
    output_audit = conversion.get("output_audit") or {}
    # Re-run the converter input audit so CSV bytes/counts are checked against
    # the export manifest, not merely against the manifest file hash.
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    current_csv_audit = validate_qlib_csv_inputs(csv_dir)
    if input_audit.get("export_manifest_sha256") != _sha256(export_path):
        raise ValueError("Qlib conversion input lineage does not match the current CSV export manifest")
    if (input_audit.get("instrument_count") != current_csv_audit.get("instrument_count")
            or input_audit.get("row_count") != current_csv_audit.get("row_count")
            or input_audit.get("instruments") != current_csv_audit.get("instruments")):
        raise ValueError("Qlib conversion input audit does not match the current validated CSV files")
    expected_feature_count = input_audit.get("instrument_count", 0) * len(FIELDS)
    if output_audit.get("feature_bin_count") != expected_feature_count:
        raise ValueError("Qlib conversion manifest has an incomplete feature BIN inventory")
    if len(output_audit.get("feature_files", [])) != expected_feature_count:
        raise ValueError("Qlib conversion manifest feature BIN list is incomplete")
    if input_audit.get("instrument_count") != output_audit.get("instrument_rows"):
        raise ValueError("Qlib conversion instrument count differs between input and output audits")
    if input_audit.get("calendar_date_count") != output_audit.get("calendar_rows"):
        raise ValueError("Qlib conversion calendar count differs between input and output audits")
    qlib_root = qlib_dir.resolve()
    for item in output_audit.get("feature_files", []):
        path = (qlib_root / item["file"]).resolve()
        try:
            path.relative_to(qlib_root)
        except ValueError as exc:
            raise ValueError(f"Qlib feature BIN path escapes provider directory: {item.get('file')}") from exc
        if not path.is_file() or path.stat().st_size != item.get("size_bytes") or _sha256(path) != item.get("sha256"):
            raise ValueError(f"Qlib BIN output integrity check failed: {item.get('file')}")
    calendar = qlib_dir / "calendars" / "day.txt"
    instruments = qlib_dir / "instruments" / "all.txt"
    if not calendar.is_file() or _sha256(calendar) != output_audit.get("calendar_sha256"):
        raise ValueError("Qlib calendar does not match the conversion manifest")
    if not instruments.is_file() or _sha256(instruments) != output_audit.get("instruments_sha256"):
        raise ValueError("Qlib instruments file does not match the conversion manifest")
    return {
        "conversion_manifest_sha256": _sha256(conversion_path),
        "export_manifest_sha256": _sha256(export_path),
        "feature_bin_count": len(output_audit.get("feature_files", [])),
        "instrument_count": input_audit.get("instrument_count"),
        "calendar_date_count": input_audit.get("calendar_date_count"),
    }


def read_csv_rows(path: Path) -> list[dict]:
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        return [
            {"date": date.fromisoformat(row["date"]), **{
                field: Decimal(row[field]) for field in FIELDS
            }}
            for row in csv.DictReader(stream)
        ]


def _as_date(value) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime().date()
    return date.fromisoformat(str(value)[:10])


def validate_provider_rows(expected_rows: list[dict], actual_rows: list[dict], *,
                           symbol: str, abs_tolerance: Decimal = Decimal("0.00001"),
                           rel_tolerance: Decimal = Decimal("0.000001")) -> dict:
    """Require exact date coverage and numerically equivalent provider values."""
    expected = {_as_date(row["date"]): row for row in expected_rows}
    actual = {_as_date(row["date"]): row for row in actual_rows}
    if len(expected) != len(expected_rows) or len(actual) != len(actual_rows):
        raise ValueError(f"duplicate dates in Qlib provider data for {symbol}")
    if set(expected) != set(actual):
        raise ValueError(
            f"Qlib DataProvider date mismatch for {symbol}: "
            f"missing={sorted(set(expected) - set(actual))}, "
            f"unexpected={sorted(set(actual) - set(expected))}"
        )
    max_abs_error = Decimal("0")
    for day in sorted(expected):
        for field in FIELDS:
            left = Decimal(str(expected[day][field]))
            right = Decimal(str(actual[day][field]))
            if not left.is_finite() or not right.is_finite():
                raise ValueError(f"non-finite {field} from Qlib DataProvider for {symbol} {day}")
            error = abs(left - right)
            max_abs_error = max(max_abs_error, error)
            allowed = max(abs_tolerance, abs(left) * rel_tolerance)
            if error > allowed:
                raise ValueError(
                    f"Qlib DataProvider value mismatch for {symbol} {day} {field}: "
                    f"csv={left}, qlib={right}, tolerance={allowed}"
                )
    return {
        "symbol": symbol, "row_count": len(expected),
        "start_date": min(expected).isoformat(), "end_date": max(expected).isoformat(),
        "max_absolute_error": str(max_abs_error),
    }


def _provider_rows(frame) -> list[dict]:
    if frame is None or frame.empty:
        return []
    result = []
    for index, values in frame.iterrows():
        if isinstance(index, tuple):
            day_value = index[-1]
        else:
            day_value = index
        row = {"date": _as_date(day_value)}
        for field in FIELDS:
            column = f"${field}"
            if column not in frame.columns:
                raise ValueError(f"Qlib DataProvider did not return required field {column}")
            value = values[column]
            if value is None or (isinstance(value, float) and math.isnan(value)):
                raise ValueError(f"Qlib DataProvider returned null {column} at {day_value}")
            row[field] = Decimal(str(value))
        result.append(row)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qlib-dir", type=Path, required=True,
                        help="Qlib provider directory produced by convert_qlib_csv_to_bin.py")
    parser.add_argument("--csv-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--abs-tolerance", default="0.00001")
    parser.add_argument("--rel-tolerance", default="0.000001")
    args = parser.parse_args()

    try:
        import qlib
        from qlib.constant import REG_CN
        from qlib.data import D
    except ImportError as exc:
        raise SystemExit("Qlib must be installed in the selected Python environment") from exc

    try:
        lineage = validate_conversion_lineage(args.qlib_dir, args.csv_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc

    qlib.init(provider_uri=str(args.qlib_dir.resolve()), region=REG_CN)
    reports = []
    for path in sorted(args.csv_dir.glob("*.csv")):
        symbol = path.stem
        expected = read_csv_rows(path)
        if not expected:
            raise SystemExit(f"empty Qlib CSV input: {path}")
        actual_frame = D.features(
            [symbol], [f"${field}" for field in FIELDS],
            start_time=expected[0]["date"].isoformat(),
            end_time=expected[-1]["date"].isoformat(), freq="day",
        )
        actual = _provider_rows(actual_frame)
        reports.append(validate_provider_rows(
            expected, actual, symbol=symbol,
            abs_tolerance=Decimal(args.abs_tolerance),
            rel_tolerance=Decimal(args.rel_tolerance),
        ))

    report = {
        "status": "passed", "instrument_count": len(reports),
        "row_count": sum(item["row_count"] for item in reports),
        "fields": list(FIELDS), "reports": reports,
        "lineage": lineage,
        "provider_uri": str(args.qlib_dir.resolve()),
        "csv_dir": str(args.csv_dir.resolve()),
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
