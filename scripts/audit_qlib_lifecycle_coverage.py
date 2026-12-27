#!/usr/bin/env python3
"""Build a Qlib lifecycle-coverage audit from normalized lifecycle intervals."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.metadata import MetadataCatalog
try:
    from scripts.qlib_manifest_evidence import verify_source_manifests
except ModuleNotFoundError:  # direct `python scripts/...` execution
    from qlib_manifest_evidence import verify_source_manifests


def _date(value, field):
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date") from exc


def _jsonl(path: Path):
    rows = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number} contains invalid JSON") from exc
            if not isinstance(item, dict):
                raise ValueError(f"{path}:{number} must be a JSON object")
            rows.append(item)
    return rows


def build_lifecycle_audit(*, csv_manifest: dict, lifecycle_rows: list[dict],
                          evidence: dict, lifecycle_sha256: str) -> dict:
    if csv_manifest.get("format") != "qlib_csv":
        raise ValueError("CSV manifest format must be qlib_csv")
    start, end = _date(csv_manifest.get("start_date"), "CSV start_date"), _date(csv_manifest.get("end_date"), "CSV end_date")
    files = csv_manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("CSV manifest must contain per-symbol file ranges")
    expected = {}
    for item in files:
        symbol = item.get("symbol")
        if not isinstance(symbol, str) or symbol in expected:
            raise ValueError("CSV manifest contains an invalid or duplicate symbol")
        first, last = _date(item.get("first_date"), "first_date"), _date(item.get("last_date"), "last_date")
        if first is None or last is None or first > last or first < start or last > end:
            raise ValueError(f"invalid exported date interval for {symbol}")
        expected[symbol] = (first, last)

    intervals = {}
    for row in lifecycle_rows:
        code = row.get("security_code")
        if not isinstance(code, str) or "." not in code:
            raise ValueError("lifecycle row requires canonical security_code")
        symbol = code.rsplit(".", 1)[1] + code.split(".", 1)[0]
        if symbol not in expected:
            continue
        kind = row.get("lifecycle_type")
        if kind not in {"listing", "trading", "delisting", "termination"}:
            raise ValueError(f"invalid lifecycle_type for {code}: {kind!r}")
        valid_from = _date(row.get("valid_from"), "valid_from")
        valid_to = _date(row.get("valid_to"), "valid_to")
        if valid_from is None or (valid_to is not None and valid_to <= valid_from):
            raise ValueError(f"invalid lifecycle interval for {code}")
        intervals.setdefault(symbol, []).append((kind, valid_from, valid_to, row.get("source"), row.get("source_record_id")))

    missing, conflicts, unknown, covered = [], [], [], []
    for symbol, (first, last) in sorted(expected.items()):
        rows = intervals.get(symbol, [])
        listing = [r for r in rows if r[0] == "listing"]
        if not listing:
            missing.append(symbol)
            continue
        # A listing interval must begin no later than the first exported bar.
        # A known termination/delisting boundary must be strictly after the last
        # exported bar; valid_to is exclusive by the registry contract.
        starts = [r[1] for r in listing]
        if len(set(starts)) > 1:
            conflicts.append(symbol)
            continue
        if min(starts) > first:
            unknown.append(symbol)
            continue
        # Multiple sources may report the same lifecycle boundary. Different
        # dates for the same event type are a source conflict, not a reason to
        # silently select the earliest date.
        terminal_dates_by_kind = {}
        terminal_dates = set()
        for row in rows:
            if row[0] in {"delisting", "termination"}:
                terminal_dates_by_kind.setdefault(row[0], set()).add(row[1])
                terminal_dates.add(row[1])
        if (any(len(dates) > 1 for dates in terminal_dates_by_kind.values())
                or len(terminal_dates) > 1
                or (terminal_dates and min(terminal_dates) <= min(starts))):
            conflicts.append(symbol)
            continue
        # Delisting/termination lifecycle rows begin on the first invalid day;
        # valid_to is the exclusive end of that state, not the delisting date.
        ends = [r[1] for r in rows if r[0] in {"delisting", "termination"}]
        # A bounded listing/trading interval also stops being valid at its
        # exclusive valid_to boundary.
        ends.extend(r[2] for r in rows if r[0] in {"listing", "trading"} and r[2] is not None)
        if ends and min(ends) <= last:
            conflicts.append(symbol)
            continue
        if any(not r[3] or not r[4] for r in rows):
            unknown.append(symbol)
            continue
        covered.append(symbol)

    evidence_symbols = evidence.get("covered_symbols")
    evidence_ok = (
        evidence.get("source_coverage_verified") is True
        and isinstance(evidence.get("source_manifest_ids"), list)
        and bool(evidence.get("source_manifest_ids"))
        and isinstance(evidence_symbols, list)
        and sorted(set(evidence_symbols)) == sorted(expected)
        and len(evidence_symbols) == len(expected)
        and evidence.get("catalog_verified_source_manifest_ids") == evidence.get("source_manifest_ids")
    )
    missing_count = len(set(missing) | (set(expected) - set(covered) - set(conflicts) - set(unknown)))
    status = "complete" if evidence_ok and not missing_count and not conflicts and not unknown else "coverage_gap"
    return {
        "report_version": "1.0.0", "status": status,
        "source_coverage_verified": evidence_ok,
        "expected_start_date": start.isoformat(), "expected_end_date": end.isoformat(),
        "covered_symbols": sorted(covered), "missing_security_count": missing_count,
        "conflict_count": len(conflicts), "unknown_interval_count": len(unknown),
        "missing_symbols": sorted(set(missing)),
        "conflict_symbols": sorted(set(conflicts)),
        "unknown_interval_symbols": sorted(set(unknown)),
        "source_manifest_ids": evidence.get("source_manifest_ids", []),
        "catalog_verified_source_manifests": evidence.get("catalog_verified_source_manifests", []),
        "lifecycle_rows": len(lifecycle_rows), "lifecycle_jsonl_sha256": lifecycle_sha256,
        "csv_manifest_sha256": evidence.get("csv_manifest_sha256"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-manifest", type=Path, required=True)
    parser.add_argument("--lifecycle-jsonl", type=Path, required=True)
    parser.add_argument("--source-evidence-json", type=Path, required=True)
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--source-manifest-dataset", action="append", required=True,
                        help="Allowed catalog dataset for source_manifest_ids; repeat for multiple datasets")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw_manifest = args.csv_manifest.read_bytes()
    raw_lifecycle = args.lifecycle_jsonl.read_bytes()
    manifest = json.loads(raw_manifest)
    evidence = json.loads(args.source_evidence_json.read_text(encoding="utf-8"))
    evidence["csv_manifest_sha256"] = hashlib.sha256(raw_manifest).hexdigest()
    with MetadataCatalog(args.catalog_path) as catalog:
        verified = verify_source_manifests(
            catalog, evidence.get("source_manifest_ids", []), args.source_manifest_dataset,
        )
    evidence["catalog_verified_source_manifests"] = verified
    evidence["catalog_verified_source_manifest_ids"] = [item["manifest_id"] for item in verified]
    report = build_lifecycle_audit(
        csv_manifest=manifest, lifecycle_rows=_jsonl(args.lifecycle_jsonl),
        evidence=evidence, lifecycle_sha256=hashlib.sha256(raw_lifecycle).hexdigest(),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
