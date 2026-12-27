#!/usr/bin/env python3
"""Export audited stock_daily_preferred data to versioned Qlib CSV files."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq

from ashare_data.metadata import MetadataCatalog

FIELDS = ("open", "high", "low", "close", "volume", "money", "factor")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _code_version(explicit: str | None) -> str:
    if explicit:
        return explicit
    configured = os.environ.get("ASHAREDATA_CODE_VERSION")
    if configured:
        return configured
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True,
            text=True, timeout=5,
        )
        return result.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _read_manifest_rows(catalog, data_root: Path, dataset: str, manifest_id: str):
    manifests = {item["manifest_id"]: item for item in catalog.list_manifests(dataset)}
    manifest = manifests.get(manifest_id)
    if manifest is None or manifest["quality_status"] != "passed":
        raise ValueError(f"{manifest_id} is not a quality-passed {dataset} manifest")
    rows = []
    root = data_root.resolve()
    for item in catalog.list_files(manifest_id):
        if item["file_path"].endswith(".parquet"):
            path = (root / item["file_path"]).resolve()
            try:
                path.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"manifest file escapes data root: {item['file_path']}") from exc
            if not path.is_file():
                raise FileNotFoundError(path)
            if _sha256(path) != item["sha256"]:
                raise ValueError(f"manifest file checksum mismatch: {item['file_path']}")
            rows.extend(pq.read_table(path).to_pylist())
    if not rows:
        raise ValueError(f"{dataset} manifest contains no Parquet rows: {manifest_id}")
    if len(rows) != manifest["row_count"]:
        raise ValueError(
            f"{dataset} manifest row_count mismatch for {manifest_id}: "
            f"catalog={manifest['row_count']} actual={len(rows)}"
        )
    return rows


def _select_export_rows(rows, start: date | None, end: date | None, *, allow_conflicts: bool = False):
    if not rows:
        raise ValueError("no preferred stock bars available")
    export_start = start or min(row["trade_date"] for row in rows)
    export_end = end or max(row["trade_date"] for row in rows)
    if export_start > export_end:
        raise ValueError("export start date cannot be later than end date")
    selected = [row for row in rows if export_start <= row["trade_date"] <= export_end]
    if not selected:
        raise ValueError("no preferred stock bars in requested export range")
    conflicts = [row for row in selected if row.get("reconciliation_status") == "conflict"]
    if conflicts and not allow_conflicts:
        raise ValueError(
            f"preferred daily dataset contains {len(conflicts)} conflict rows "
            "inside the requested export range; resolve them or explicitly "
            "pass --allow-conflicts"
        )
    return selected, export_start, export_end, len(conflicts)


def _symbol(code: str) -> str:
    base, exchange = code.rsplit(".", 1)
    exchange = exchange.upper()
    if exchange not in {"SH", "SZ", "BJ"}:
        raise ValueError(f"unsupported Qlib CN exchange suffix: {exchange}")
    if len(base) != 6 or not base.isdigit():
        raise ValueError(f"invalid A-share security code: {code}")
    return f"{exchange}{base}"


def _factor_map(rows, start: date, end: date | None = None, *, security_codes: set[str] | None = None):
    """Keep every action after the first exported date, including actions after end.

    QFQ values for historical bars depend on later ex-dates. Truncating the
    adjustment events at the export end date silently produces stale factors.
    """
    events = {}
    for row in rows:
        code, ex_date = row["security_code"], row["ex_date"]
        # Adjustment manifests are market-wide; unrelated securities must not
        # affect duplicate detection or block an export for a narrower universe.
        if security_codes is not None and code not in security_codes:
            continue
        if ex_date < start:
            continue
        key = (code, ex_date)
        if key in events:
            raise ValueError(f"duplicate adjustment factor event: {key}")
        value = Decimal(str(row["adjustment_factor"]))
        if not value.is_finite() or value <= 0:
            raise ValueError(f"invalid adjustment factor for {key}")
        events[key] = value
    by_code = {}
    for (code, ex_date), value in events.items():
        by_code.setdefault(code, []).append((ex_date, value))
    for code in by_code:
        by_code[code].sort()
    return by_code


def _qfq_factor(code: str, trade_date: date, events) -> Decimal:
    result = Decimal("1")
    for ex_date, value in events.get(code, []):
        if ex_date > trade_date:
            result *= Decimal("1") / value
    return result


def _adjusted_value(value, factor: Decimal, *, divide: bool = False):
    if value is None:
        return None
    number = Decimal(str(value))
    return number / factor if divide else number * factor


def _qlib_factor(code: str, trade_date: date, first_date: date, events) -> Decimal:
    """Qlib factor = adjusted/original, normalized to 1 on first exported bar."""
    first_factor = _qfq_factor(code, first_date, events)
    if first_factor <= 0:
        raise ValueError(f"invalid first-date QFQ factor for {code}")
    return _qfq_factor(code, trade_date, events) / first_factor


def _validate_export_coverage(
    coverage_audit: dict, preferred_coverage: dict, *,
    export_start: date, export_end: date, row_count: int,
) -> None:
    """Bind the upstream acceptance report to the exact rows and date range exported."""
    if coverage_audit.get("status") != "complete":
        raise ValueError("Qlib export requires complete preferred-bar coverage")
    if coverage_audit.get("expected_start_date") != export_start.isoformat():
        raise ValueError("coverage audit start date does not match the exact preferred-bar export range")
    if coverage_audit.get("expected_end_date") != export_end.isoformat():
        raise ValueError("coverage audit end date does not match the exact preferred-bar export range")
    if coverage_audit.get("calendar_baseline_complete") is not True:
        raise ValueError("Qlib export requires a verified complete trading-calendar baseline")
    if coverage_audit.get("suspension_events_complete") is not True:
        raise ValueError("Qlib export requires a verified complete suspension-event baseline")
    if (preferred_coverage.get("observed_rows") != row_count
            or preferred_coverage.get("expected_rows") != row_count
            or preferred_coverage.get("missing_rows") != 0
            or preferred_coverage.get("out_of_scope_rows") != 0):
        raise ValueError("coverage audit row count does not match the exact preferred-bar export range")


def _validate_export_plan(
    plan: dict, *, rows: list[dict], stock_daily_manifest_id: str,
    export_start: date, export_end: date, conflict_count: int,
    allow_conflicts: bool,
) -> None:
    """Bind audited plan rows exactly to the preferred-bar rows being exported."""
    if plan.get("format") != "qlib_csv" or plan.get("plan_only") is not True:
        raise ValueError("export plan must be a qlib_csv plan-only manifest")
    if plan.get("stock_daily_manifest_id") != stock_daily_manifest_id:
        raise ValueError("export plan stock-daily manifest does not match export input")
    if plan.get("start_date") != export_start.isoformat() or plan.get("end_date") != export_end.isoformat():
        raise ValueError("export plan date range does not match selected stock bars")
    if plan.get("allow_conflict_rows") is not bool(allow_conflicts):
        raise ValueError("export plan conflict override does not match export invocation")
    if plan.get("conflict_rows_in_export_range") != conflict_count:
        raise ValueError("export plan conflict count does not match selected stock bars")

    actual = {}
    seen = set()
    for row in rows:
        code, day = row["security_code"], row["trade_date"]
        key = (code, day)
        if key in seen:
            raise ValueError(f"duplicate preferred stock bar: {key}")
        seen.add(key)
        actual.setdefault(_symbol(code), []).append(day)
    actual_files = [
        {
            "symbol": symbol, "first_date": min(days).isoformat(),
            "last_date": max(days).isoformat(), "row_count": len(days),
        }
        for symbol, days in sorted(actual.items())
    ]
    planned_files = [
        {
            "symbol": item.get("symbol"), "first_date": item.get("first_date"),
            "last_date": item.get("last_date"), "row_count": item.get("row_count"),
        }
        for item in plan.get("files", [])
    ]
    if planned_files != actual_files:
        raise ValueError("export plan per-security date ranges/row counts do not match selected stock bars")
    if plan.get("symbols") != len(actual_files) or plan.get("rows") != len(rows):
        raise ValueError("export plan universe or total row count does not match selected stock bars")


def _validate_lifecycle_coverage(audit: dict, *, symbols: list[str], export_start: date, export_end: date) -> None:
    """Require explicit, conflict-free lifecycle evidence for the exact export universe."""
    if audit.get("status") != "complete":
        raise ValueError("Qlib export requires complete security-lifecycle coverage")
    if audit.get("source_coverage_verified") is not True:
        raise ValueError("Qlib export requires verified lifecycle source coverage")
    if audit.get("expected_start_date") != export_start.isoformat():
        raise ValueError("lifecycle audit start date does not match the export range")
    if audit.get("expected_end_date") != export_end.isoformat():
        raise ValueError("lifecycle audit end date does not match the export range")
    if audit.get("missing_security_count") != 0:
        raise ValueError("lifecycle audit contains securities without verified lifecycle coverage")
    if audit.get("conflict_count") != 0 or audit.get("unknown_interval_count") != 0:
        raise ValueError("lifecycle audit contains conflicting or unknown security intervals")
    reported = audit.get("covered_symbols")
    if not isinstance(reported, list) or sorted(set(reported)) != symbols or len(reported) != len(symbols):
        raise ValueError("lifecycle audit security universe does not exactly match the Qlib export")

def _validate_adjustment_coverage(audit: dict, *, symbols: list[str], export_start: date, export_end: date) -> None:
    """Require adjustment-factor completeness evidence for every exported security."""
    if audit.get("status") != "complete" or audit.get("source_coverage_verified") is not True:
        raise ValueError("QFQ export requires verified complete adjustment-factor coverage")
    if audit.get("expected_start_date") != export_start.isoformat():
        raise ValueError("adjustment audit start date does not match the export range")
    try:
        coverage_as_of = date.fromisoformat(str(audit.get("coverage_as_of_date")))
        covered_through = date.fromisoformat(str(audit.get("covered_through_date")))
    except ValueError as exc:
        raise ValueError("adjustment audit requires valid coverage_as_of_date and covered_through_date") from exc
    if coverage_as_of < export_end or covered_through < coverage_as_of:
        raise ValueError("adjustment audit does not cover through its verified as-of horizon")
    if audit.get("missing_security_count") != 0 or audit.get("missing_factor_count") != 0:
        raise ValueError("adjustment audit contains missing security/factor coverage")
    if audit.get("conflict_count") != 0 or audit.get("unknown_terms_count") != 0:
        raise ValueError("adjustment audit contains conflicts or unknown corporate-action terms")
    reported = audit.get("covered_symbols")
    if not isinstance(reported, list) or sorted(set(reported)) != symbols or len(reported) != len(symbols):
        raise ValueError("adjustment audit security universe does not exactly match the Qlib export")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-daily-manifest", required=True)
    parser.add_argument("--export-plan-json", type=Path, required=True,
                        help="Exact pre-audit export plan used by lifecycle/QFQ audits")
    parser.add_argument("--adjustment-manifest")
    parser.add_argument("--adjustment-audit-json", help="Verified adjustment-factor coverage audit for the exact export universe and range")
    parser.add_argument("--coverage-audit-json", required=True,
                        help="Complete preferred-bar coverage audit for the exact export range")
    parser.add_argument("--lifecycle-audit-json", required=True,
                        help="Verified lifecycle audit for the exact export securities and date range")
    parser.add_argument("--price-mode", choices=("raw", "qfq"), default="raw")
    parser.add_argument("--factor-coverage-verified", action="store_true",
                        help="Explicitly assert adjustment-factor history is complete for the export range")
    parser.add_argument("--allow-conflicts", action="store_true")
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--code-version", help="Source revision or immutable build identifier")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    if args.price_mode == "qfq":
        if not args.adjustment_manifest:
            raise SystemExit("--adjustment-manifest is required for qfq mode")
        if not args.factor_coverage_verified:
            raise SystemExit("qfq export requires --factor-coverage-verified after full corporate-action validation")
        if not args.adjustment_audit_json:
            raise SystemExit("--adjustment-audit-json is required for qfq export")
    elif args.adjustment_manifest or args.adjustment_audit_json or args.factor_coverage_verified:
        raise SystemExit("adjustment manifest/audit and factor-coverage assertion are only valid in qfq mode")

    start = date.fromisoformat(args.start_date) if args.start_date else None
    end = date.fromisoformat(args.end_date) if args.end_date else None
    if start and end and start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    plan_path = Path(args.export_plan_json)
    if not plan_path.is_file():
        raise SystemExit(f"Qlib export plan does not exist: {plan_path}")
    plan_raw = plan_path.read_bytes()
    export_plan = json.loads(plan_raw.decode("utf-8"))
    plan_sha256 = hashlib.sha256(plan_raw).hexdigest()

    coverage_path = Path(args.coverage_audit_json)
    if not coverage_path.is_file():
        raise SystemExit(f"coverage audit JSON does not exist: {coverage_path}")
    coverage_raw = coverage_path.read_bytes()
    coverage_audit = json.loads(coverage_raw.decode("utf-8"))
    lifecycle_path = Path(args.lifecycle_audit_json)
    if not lifecycle_path.is_file():
        raise SystemExit(f"lifecycle audit JSON does not exist: {lifecycle_path}")
    lifecycle_raw = lifecycle_path.read_bytes()
    lifecycle_audit = json.loads(lifecycle_raw.decode("utf-8"))
    if lifecycle_audit.get("csv_manifest_sha256") != plan_sha256:
        raise SystemExit("lifecycle audit was not generated from the exact supplied Qlib export plan")
    adjustment_audit = None
    adjustment_audit_path = None
    if args.price_mode == "qfq":
        adjustment_audit_path = Path(args.adjustment_audit_json)
        if not adjustment_audit_path.is_file():
            raise SystemExit(f"adjustment audit JSON does not exist: {adjustment_audit_path}")
        adjustment_audit = json.loads(adjustment_audit_path.read_text(encoding="utf-8"))
        if adjustment_audit.get("csv_manifest_sha256") != plan_sha256:
            raise SystemExit("adjustment audit was not generated from the exact supplied Qlib export plan")
    if "coverage_audit" in coverage_audit:
        coverage_audit = coverage_audit["coverage_audit"]
    preferred_coverage = coverage_audit.get("sources", {}).get("preferred")
    if (coverage_audit.get("status") != "complete" or not preferred_coverage
            or preferred_coverage.get("missing_rows") != 0
            or preferred_coverage.get("out_of_scope_rows") != 0):
        raise SystemExit("Qlib export requires complete preferred-bar coverage with no missing/out-of-scope rows")
    output_dir = args.output_dir
    if output_dir.exists() and any(output_dir.iterdir()):
        raise SystemExit("output directory must be empty; use a new versioned directory")

    with MetadataCatalog(args.catalog_path) as catalog:
        stock_rows = _read_manifest_rows(
            catalog, args.data_root, "stock_daily_preferred", args.stock_daily_manifest,
        )
        adjustment_rows = []
        if args.price_mode == "qfq":
            adjustment_rows = _read_manifest_rows(
                catalog, args.data_root, "adjustment_factors", args.adjustment_manifest,
            )

    stock_rows, export_start, export_end, conflict_count = _select_export_rows(
        stock_rows, start, end, allow_conflicts=args.allow_conflicts,
    )
    _validate_export_plan(
        export_plan, rows=stock_rows, stock_daily_manifest_id=args.stock_daily_manifest,
        export_start=export_start, export_end=export_end,
        conflict_count=conflict_count, allow_conflicts=args.allow_conflicts,
    )
    _validate_export_coverage(
        coverage_audit, preferred_coverage,
        export_start=export_start, export_end=export_end, row_count=len(stock_rows),
    )
    export_symbols = sorted({_symbol(row["security_code"]) for row in stock_rows})
    _validate_lifecycle_coverage(lifecycle_audit, symbols=export_symbols,
                                 export_start=export_start, export_end=export_end)
    if adjustment_audit is not None:
        _validate_adjustment_coverage(adjustment_audit, symbols=export_symbols,
                                      export_start=export_start, export_end=export_end)
    export_security_codes = {row["security_code"] for row in stock_rows}
    factors = (_factor_map(adjustment_rows, export_start, security_codes=export_security_codes)
               if adjustment_rows else {})

    grouped = {}
    seen = set()
    for row in stock_rows:
        code, day = row["security_code"], row["trade_date"]
        key = (code, day)
        if key in seen:
            raise ValueError(f"duplicate preferred stock bar: {key}")
        seen.add(key)
        symbol = _symbol(code)
        grouped.setdefault(symbol, []).append({
            "_security_code": code, "date": day.isoformat(),
            "open": row.get("open"), "high": row.get("high"),
            "low": row.get("low"), "close": row.get("close"),
            "volume": row.get("volume"), "money": row.get("turnover"),
            "factor": Decimal("1"),
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for symbol, rows in sorted(grouped.items()):
        rows.sort(key=lambda row: row["date"])
        first_date = date.fromisoformat(rows[0]["date"])
        code = rows[0]["_security_code"]
        for row in rows:
            day = date.fromisoformat(row["date"])
            factor = _qlib_factor(code, day, first_date, factors) if args.price_mode == "qfq" else Decimal("1")
            if args.price_mode == "qfq":
                for field in ("open", "high", "low", "close"):
                    row[field] = _adjusted_value(row[field], factor)
                row["volume"] = _adjusted_value(row["volume"], factor, divide=True)
            row["factor"] = factor
            row.pop("_security_code", None)
        path = output_dir / f"{symbol}.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=("date", *FIELDS))
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    key: (format(value, "f") if isinstance(value, Decimal) else value)
                    for key, value in row.items()
                })
        files.append({
            "symbol": symbol, "file": path.name, "row_count": len(rows),
            "first_date": rows[0]["trade_date"].isoformat(),
            "last_date": rows[-1]["trade_date"].isoformat(),
            "sha256": _sha256(path),
        })

    manifest = {
        "format": "qlib_csv",
        "manifest_version": "1.2.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": _code_version(args.code_version),
        "price_mode": args.price_mode,
        "stock_daily_manifest_id": args.stock_daily_manifest,
        "export_plan_sha256": plan_sha256,
        "export_plan_version": export_plan.get("plan_version"),
        "adjustment_manifest_id": args.adjustment_manifest,
        "factor_coverage_verified": bool(args.factor_coverage_verified),
        "adjustment_event_rows_loaded": len(adjustment_rows),
        "coverage_audit_status": coverage_audit.get("status"),
        "coverage_audit_sha256": hashlib.sha256(coverage_raw).hexdigest(),
        "lifecycle_audit_status": lifecycle_audit.get("status"),
        "lifecycle_audit_sha256": hashlib.sha256(lifecycle_raw).hexdigest(),
        "adjustment_audit_status": adjustment_audit.get("status") if adjustment_audit else None,
        "adjustment_coverage_as_of_date": adjustment_audit.get("coverage_as_of_date") if adjustment_audit else None,
        "adjustment_audit_sha256": hashlib.sha256(adjustment_audit_path.read_bytes()).hexdigest() if adjustment_audit_path else None,
        "coverage_audit_expected_rows": preferred_coverage.get("expected_rows"),
        "allow_conflict_rows": bool(args.allow_conflicts),
        "conflict_rows_in_export_range": conflict_count,
        "start_date": export_start.isoformat(),
        "end_date": export_end.isoformat(),
        "symbols": len(files),
        "rows": sum(item["row_count"] for item in files),
        "files": files,
        "required_fields": ["open", "high", "low", "close", "volume", "money", "factor"],
    }
    (output_dir / "qlib_export_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
