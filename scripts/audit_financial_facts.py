"""Audit and reconcile point-in-time financial facts from Parquet or JSONL."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ashare_data.financial_audit import audit_financial_facts


def _parse_date(value: Any, field: str):
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date") from exc


def _parse_datetime(value: Any, field: str):
    if isinstance(value, datetime):
        result = value
    else:
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return result


def _read(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq
        rows = pq.read_table(path).to_pylist()
    elif path.suffix.lower() in {".jsonl", ".ndjson"}:
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    else:
        raise ValueError("input must be .parquet, .jsonl or .ndjson")
    for index, row in enumerate(rows):
        row["report_period"] = _parse_date(row.get("report_period"), f"row {index} report_period")
        row["announcement_date"] = _parse_date(
            row.get("announcement_date"), f"row {index} announcement_date"
        )
        row["available_at"] = _parse_datetime(
            row.get("available_at"), f"row {index} available_at"
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", type=Path, required=True,
                        help="Normalized financial_facts Parquet/JSONL; repeat per source")
    parser.add_argument("--as-of", required=True,
                        help="PIT cutoff ISO timestamp including timezone, e.g. 2026-05-01T00:00:00+08:00")
    parser.add_argument("--expected-security-codes-file", type=Path)
    parser.add_argument("--source-priority", default="tqcenter,akshare,baostock,efinance,cninfo")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--selected-output", type=Path,
                        help="Optional JSONL containing reconciled PIT facts")
    args = parser.parse_args()

    rows = []
    for path in args.input:
        for row in _read(path):
            row["_input_file"] = path.name
            rows.append(row)
    expected = []
    if args.expected_security_codes_file:
        expected = [
            line.strip().upper()
            for line in args.expected_security_codes_file.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    priority = tuple(item.strip() for item in args.source_priority.split(",") if item.strip())
    report = audit_financial_facts(
        rows,
        expected_security_codes=expected,
        as_of=_parse_datetime(args.as_of, "--as-of"),
        source_priority=priority,
    )
    report["input_files"] = [str(path) for path in args.input]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    if args.selected_output:
        args.selected_output.parent.mkdir(parents=True, exist_ok=True)
        with args.selected_output.open("w", encoding="utf-8") as stream:
            for row in report["selected_facts"]:
                stream.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({
        "status": report["status"],
        "row_count": report["row_count"],
        "selected_fact_count": report["selected_fact_count"],
        "cross_source_conflict_count": report["cross_source_conflict_count"],
        "pit_violation_count": report["pit_violation_count"],
        "error_count": report["error_count"],
        "warning_count": report["warning_count"],
        "output": str(args.output),
        "selected_output": str(args.selected_output) if args.selected_output else None,
    }, ensure_ascii=False, indent=2))
    return 2 if report["error_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
