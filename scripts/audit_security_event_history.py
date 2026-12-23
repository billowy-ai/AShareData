"""Audit normalized security-event history from Parquet or JSONL."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ashare_data.security_event_audit import audit_security_event_history


def _parse_date(value: Any, field: str):
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date") from exc


def _load_rows(path: Path) -> list[dict[str, Any]]:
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
        for field in ("announcement_date", "effective_date", "end_date"):
            row[field] = _parse_date(row.get(field), f"row {index} {field}")
        announced_at = row.get("announced_at")
        if isinstance(announced_at, str) and announced_at:
            row["announced_at"] = datetime.fromisoformat(
                announced_at.replace("Z", "+00:00")
            )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True,
                        help="Normalized security_events Parquet or JSONL")
    parser.add_argument("--expected-security-codes-file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    rows = _load_rows(args.input)
    expected = []
    if args.expected_security_codes_file:
        expected = [
            line.strip().upper()
            for line in args.expected_security_codes_file.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    report = audit_security_event_history(
        rows, expected_security_codes=expected,
    )
    report["input_file"] = args.input.name
    report["input_row_count"] = len(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "status": report["status"],
        "row_count": report["row_count"],
        "security_count": report["security_count"],
        "error_count": report["error_count"],
        "warning_count": report["warning_count"],
        "output": str(args.output),
    }, ensure_ascii=False, indent=2))
    return 2 if report["error_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
