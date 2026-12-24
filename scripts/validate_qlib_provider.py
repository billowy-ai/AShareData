#!/usr/bin/env python3
"""Read Qlib BIN data through Qlib DataProvider and compare it with source CSV."""
from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

FIELDS = ("open", "high", "low", "close", "volume", "money", "factor")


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
