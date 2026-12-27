#!/usr/bin/env python3
"""Build a Qlib QFQ adjustment-factor coverage audit from DERIVED factor rows."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ashare_data.metadata import MetadataCatalog
try:
    from scripts.qlib_manifest_evidence import verify_source_manifests
except ModuleNotFoundError:  # direct `python scripts/...` execution
    from qlib_manifest_evidence import verify_source_manifests


def _date(value, field):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO date") from exc


def _jsonl(path: Path):
    rows = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number} contains invalid JSON") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{number} must be a JSON object")
            rows.append(row)
    return rows


def build_adjustment_audit(*, csv_manifest: dict, factor_rows: list[dict],
                           evidence: dict, factor_sha256: str) -> dict:
    if csv_manifest.get("format") != "qlib_csv":
        raise ValueError("CSV manifest format must be qlib_csv")
    start, end = _date(csv_manifest.get("start_date"), "start_date"), _date(csv_manifest.get("end_date"), "end_date")
    files = csv_manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("CSV manifest must contain exported symbols")
    symbols = sorted(item["symbol"] for item in files)
    if len(set(symbols)) != len(symbols):
        raise ValueError("CSV manifest contains duplicate symbols")
    codes = {symbol[2:] + "." + symbol[:2] for symbol in symbols}
    seen, invalid = set(), []
    for row in factor_rows:
        code = row.get("security_code")
        if code not in codes:
            continue
        ex_date = _date(row.get("ex_date"), "ex_date")
        key = (code, ex_date)
        if key in seen:
            invalid.append(f"{code}:{ex_date}:duplicate")
            continue
        seen.add(key)
        try:
            factor = Decimal(str(row.get("adjustment_factor")))
        except (InvalidOperation, ValueError):
            invalid.append(f"{code}:{ex_date}:invalid")
            continue
        if not factor.is_finite() or factor <= 0:
            invalid.append(f"{code}:{ex_date}:non_positive")

    evidence_symbols = evidence.get("covered_symbols")
    covered_through = _date(evidence.get("covered_through_date"), "covered_through_date")
    try:
        coverage_as_of = _date(evidence.get("coverage_as_of_date"), "coverage_as_of_date")
    except ValueError:
        coverage_as_of = None
    evidence_ok = (
        evidence.get("source_coverage_verified") is True
        and isinstance(evidence.get("source_manifest_ids"), list)
        and bool(evidence.get("source_manifest_ids"))
        and isinstance(evidence_symbols, list)
        and sorted(set(evidence_symbols)) == symbols
        and len(evidence_symbols) == len(symbols)
        and _date(evidence.get("expected_start_date"), "evidence.expected_start_date") == start
        and coverage_as_of is not None
        and coverage_as_of >= end
        and covered_through >= coverage_as_of
        and evidence.get("catalog_verified_source_manifest_ids") == evidence.get("source_manifest_ids")
    )
    conflict_count = evidence.get("conflict_count", 0)
    unknown_terms_count = evidence.get("unknown_terms_count", 0)
    valid_counts = all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                       for v in (conflict_count, unknown_terms_count))
    missing_security_count = len(set(symbols) - set(evidence_symbols or []))
    status = "complete" if (
        evidence_ok and not invalid and valid_counts
        and conflict_count == 0 and unknown_terms_count == 0
        and missing_security_count == 0
    ) else "coverage_gap"
    return {
        "report_version": "1.0.0", "status": status,
        "source_coverage_verified": evidence_ok,
        "expected_start_date": start.isoformat(),
        "covered_through_date": covered_through.isoformat(),
        "coverage_as_of_date": coverage_as_of.isoformat() if coverage_as_of else None,
        "covered_symbols": symbols if evidence_ok else [],
        "missing_security_count": missing_security_count,
        "missing_factor_count": len(invalid),
        "conflict_count": conflict_count if valid_counts else -1,
        "unknown_terms_count": unknown_terms_count if valid_counts else -1,
        "invalid_factor_rows": invalid,
        "factor_rows": len(factor_rows), "factor_jsonl_sha256": factor_sha256,
        "source_manifest_ids": evidence.get("source_manifest_ids", []),
        "catalog_verified_source_manifests": evidence.get("catalog_verified_source_manifests", []),
        "csv_manifest_sha256": evidence.get("csv_manifest_sha256"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-manifest", type=Path, required=True)
    parser.add_argument("--factor-jsonl", type=Path, required=True)
    parser.add_argument("--source-evidence-json", type=Path, required=True)
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--source-manifest-dataset", action="append", required=True,
                        help="Allowed catalog dataset for source_manifest_ids; repeat for multiple datasets")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw_manifest, raw_factors = args.csv_manifest.read_bytes(), args.factor_jsonl.read_bytes()
    evidence = json.loads(args.source_evidence_json.read_text(encoding="utf-8"))
    evidence["csv_manifest_sha256"] = hashlib.sha256(raw_manifest).hexdigest()
    with MetadataCatalog(args.catalog_path) as catalog:
        verified = verify_source_manifests(
            catalog, evidence.get("source_manifest_ids", []), args.source_manifest_dataset,
        )
    evidence["catalog_verified_source_manifests"] = verified
    evidence["catalog_verified_source_manifest_ids"] = [item["manifest_id"] for item in verified]
    report = build_adjustment_audit(
        csv_manifest=json.loads(raw_manifest), factor_rows=_jsonl(args.factor_jsonl),
        evidence=evidence, factor_sha256=hashlib.sha256(raw_factors).hexdigest(),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
