#!/usr/bin/env python3
"""Prepare Qlib lifecycle and adjustment audit inputs from quality-passed catalog manifests.

This command materializes source facts only. It deliberately writes unverified
coverage-evidence templates; it never attests that a provider's historical
universe or date range is complete.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ashare_data.metadata import MetadataCatalog, build_manifest, file_record, write_manifest
from ashare_data.schema.registry import arrow_schema_for, load_registry, validate_table


def _json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _read_manifest_rows(catalog, data_root: Path, dataset: str, manifest_id: str):
    matches = [
        item for item in catalog.list_manifests(dataset)
        if item["manifest_id"] == manifest_id
    ]
    if not matches:
        raise ValueError(f"manifest {manifest_id!r} is not registered for {dataset}")
    manifest = matches[0]
    if manifest["quality_status"] != "passed":
        raise ValueError(f"manifest {manifest_id!r} has not passed quality checks")
    rows = []
    root = data_root.resolve()
    for item in catalog.list_files(manifest_id):
        if not item["file_path"].endswith(".parquet"):
            continue
        path = (root / item["file_path"]).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"manifest file escapes data root: {item['file_path']}") from exc
        if not path.is_file():
            raise FileNotFoundError(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise ValueError(f"manifest file checksum mismatch: {item['file_path']}")
        rows.extend(pq.read_table(path).to_pylist())
    if not rows:
        raise ValueError(f"manifest {manifest_id!r} contains no Parquet rows")
    if len(rows) != manifest["row_count"]:
        raise ValueError(
            f"manifest row_count mismatch for {manifest_id!r}: "
            f"catalog={manifest['row_count']} actual={len(rows)}"
        )
    return rows


def lifecycle_intervals_from_events(events: list[dict]) -> list[dict]:
    """Build auditable [valid_from, valid_to) intervals from explicit events.

    Listing intervals end only when a source explicitly reports a delisting or
    termination date. Terminal events are retained as separate rows so the
    audit can verify that the exported last bar precedes the first invalid day.
    No date is inferred from last_trade, current status, or missing records.
    """
    mapping = {
        "listing": "listing",
        "delisting": "delisting",
        "termination": "termination",
        "delist": "delisting",
    }
    by_security = {}
    for index, event in enumerate(events):
        kind = mapping.get(event.get("event_type"))
        if kind is None:  # last_trade is not a confirmed delisting boundary
            continue
        code = event.get("security_code")
        event_date = event.get("event_date")
        if not isinstance(code, str) or "." not in code:
            raise ValueError(f"lifecycle event {index} has invalid security_code")
        base, exchange = code.rsplit(".", 1)
        if len(base) != 6 or not base.isdigit() or exchange not in {"SH", "SZ", "BJ"}:
            raise ValueError(f"lifecycle event {index} has invalid canonical security_code")
        if not isinstance(event_date, date):
            try:
                event_date = date.fromisoformat(str(event_date)[:10])
            except ValueError as exc:
                raise ValueError(f"lifecycle event {index} has invalid event_date") from exc
        if not event.get("source") or not event.get("source_record_id"):
            raise ValueError(f"lifecycle event {index} requires source and source_record_id")
        if not isinstance(event.get("event_id"), str) or not event["event_id"].strip():
            raise ValueError(f"lifecycle event {index} requires event_id")
        by_security.setdefault(code, []).append((kind, event_date, event))

    rows = []
    for code, facts in sorted(by_security.items()):
        terminal_dates = {
            event_date for kind, event_date, _ in facts
            if kind in {"delisting", "termination"}
        }
        # Keep the ambiguity visible to the downstream audit. It will reject
        # conflicting terminal dates instead of choosing one.
        terminal_boundary = next(iter(terminal_dates)) if len(terminal_dates) == 1 else None
        listing_dates = [event_date for kind, event_date, _ in facts if kind == "listing"]
        if terminal_boundary is not None and listing_dates and terminal_boundary <= min(listing_dates):
            raise ValueError(f"terminal lifecycle date does not follow listing date for {code}")
        for kind, event_date, event in facts:
            valid_to = terminal_boundary if kind == "listing" else None
            valid_to_evidence = [
                {
                    "event_id": terminal_event.get("event_id"),
                    "event_type": terminal_kind,
                    "event_date": terminal_date.isoformat(),
                    "source": terminal_event.get("source"),
                    "source_record_id": terminal_event.get("source_record_id"),
                }
                for terminal_kind, terminal_date, terminal_event in facts
                if kind == "listing"
                and terminal_kind in {"delisting", "termination"}
                and terminal_date == terminal_boundary
            ]
            rows.append({
                "event_id": event["event_id"],
                "security_code": code,
                "lifecycle_type": kind,
                "valid_from": event_date.isoformat(),
                "valid_to": valid_to.isoformat() if valid_to else None,
                "source": event["source"],
                "source_record_id": event["source_record_id"],
                "valid_to_evidence_json": json.dumps(
                    valid_to_evidence, ensure_ascii=False, sort_keys=True,
                ),
            })
    return sorted(rows, key=lambda row: (
        row["security_code"], row["lifecycle_type"], row["valid_from"],
        row["source"], row["source_record_id"],
    ))

def _write_jsonl(path: Path, rows: list[dict]):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, default=_json_value) + "\n")


def prepare_inputs(*, catalog, data_root: Path, csv_manifest: dict,
                   lifecycle_manifest_id: str, adjustment_manifest_id: str | None,
                   output_dir: Path, schema_registry_path: Path,
                   manifest_root: Path, code_version: str | None = None) -> dict:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("output directory must be empty; use a new versioned directory")
    lifecycle_events = _read_manifest_rows(
        catalog, data_root, "security_lifecycle_events", lifecycle_manifest_id,
    )
    lifecycle_rows = lifecycle_intervals_from_events(lifecycle_events)
    if not lifecycle_rows:
        raise ValueError("lifecycle event manifest contains no listing/delisting/termination facts")
    # Read and validate every requested source manifest before publishing any
    # output, so a missing/corrupt adjustment file cannot leave partial output.
    factors = []
    if adjustment_manifest_id:
        factors = _read_manifest_rows(
            catalog, data_root, "adjustment_factors", adjustment_manifest_id,
        )
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=False, exist_ok=True)
    lifecycle_path = output_dir / "security_lifecycle.jsonl"
    _write_jsonl(lifecycle_path, lifecycle_rows)

    # Publish the normalized interval projection as a first-class, catalogued
    # dataset with immutable parent lineage to the source event manifest.
    registry = load_registry(schema_registry_path)
    schema = arrow_schema_for(registry, "security_lifecycle_intervals")
    parquet_rows = []
    for row in lifecycle_rows:
        parquet_rows.append({
            "event_id": row["event_id"],
            "security_code": row["security_code"],
            "lifecycle_type": row["lifecycle_type"],
            "valid_from": date.fromisoformat(row["valid_from"]),
            "valid_to": date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
            "source": row["source"],
            "source_record_id": row["source_record_id"],
            "valid_to_evidence_json": row["valid_to_evidence_json"],
        })
    table = pa.Table.from_pylist(parquet_rows, schema=schema)
    validate_table(table, registry, "security_lifecycle_intervals")
    if len({row["event_id"] for row in parquet_rows}) != len(parquet_rows):
        raise ValueError("lifecycle interval event_id values must be unique")
    parquet_path = output_dir / "security_lifecycle_intervals.parquet"
    pq.write_table(table, parquet_path, compression="zstd")
    data_root.mkdir(parents=True, exist_ok=True)
    schema_fingerprint = hashlib.sha256(schema.serialize().to_pybytes()).hexdigest()
    parquet_file = file_record(
        parquet_path, root=data_root, row_count=len(parquet_rows),
        schema_fingerprint=schema_fingerprint,
    )
    resolved_code_version = (
        code_version or os.environ.get("ASHAREDATA_CODE_VERSION") or "unknown"
    )
    interval_manifest = build_manifest(
        dataset_name="security_lifecycle_intervals", dataset_version="1.0.0",
        layer="NORMALIZED", source_id=None, collected_at=datetime.now(timezone.utc),
        run_id=f"qlib-lifecycle-{lifecycle_manifest_id[:16]}",
        schema_registry_version=registry["schema_registry_version"],
        code_version=resolved_code_version, files=[parquet_file],
        row_count=len(parquet_rows),
        min_date=min(row["valid_from"] for row in parquet_rows),
        max_date=max(row["valid_from"] for row in parquet_rows),
        parent_manifest_ids=[lifecycle_manifest_id],
        parameters={"projection": "explicit_lifecycle_events_to_half_open_intervals"},
        quality_status="passed",
    )
    manifest_path = write_manifest(interval_manifest, manifest_root)
    catalog.register_manifest(interval_manifest, manifest_path=manifest_path)

    export_symbols = sorted(item["symbol"] for item in csv_manifest.get("files", []))
    lifecycle_observed = sorted({
        row["security_code"].rsplit(".", 1)[1] + row["security_code"].split(".", 1)[0]
        for row in lifecycle_rows if row["lifecycle_type"] == "listing"
    })
    lifecycle_evidence = {
        "source_coverage_verified": False,
        "source_manifest_ids": [interval_manifest.manifest_id],
        "covered_symbols": lifecycle_observed,
        "expected_export_symbols": export_symbols,
        "note": "Template only. Verify source universe and historical coverage before setting source_coverage_verified=true.",
    }
    lifecycle_evidence_path = output_dir / "lifecycle-source-coverage-evidence.json"
    lifecycle_evidence_path.write_text(
        json.dumps(lifecycle_evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )

    result = {
        "lifecycle_rows": len(lifecycle_rows),
        "lifecycle_jsonl": str(lifecycle_path),
        "lifecycle_evidence_template": str(lifecycle_evidence_path),
        "lifecycle_source_manifest_ids": [interval_manifest.manifest_id],
        "lifecycle_interval_manifest_id": interval_manifest.manifest_id,
        "lifecycle_interval_parquet": str(parquet_path),
        "lifecycle_interval_manifest_path": str(manifest_path),
        "adjustment_rows": None,
    }
    if adjustment_manifest_id:
        factor_rows = [{
            "security_code": row["security_code"],
            "ex_date": row["ex_date"],
            "adjustment_factor": row["adjustment_factor"],
        } for row in factors]
        factor_rows.sort(key=lambda row: (row["security_code"], row["ex_date"]))
        factor_path = output_dir / "adjustment_factors.jsonl"
        _write_jsonl(factor_path, factor_rows)
        observed = sorted({
            row["security_code"].rsplit(".", 1)[1] + row["security_code"].split(".", 1)[0]
            for row in factor_rows
        })
        factor_evidence = {
            "source_coverage_verified": False,
            "source_manifest_ids": [adjustment_manifest_id],
            "covered_symbols": observed,
            "expected_export_symbols": export_symbols,
            "expected_start_date": csv_manifest.get("start_date"),
            "covered_through_date": csv_manifest.get("end_date"),
            "coverage_as_of_date": None,
            "conflict_count": 0,
            "unknown_terms_count": 0,
            "note": "Template only. Confirm full ex-date horizon and explicit no-action securities before attesting coverage.",
        }
        factor_evidence_path = output_dir / "adjustment-source-coverage-evidence.json"
        factor_evidence_path.write_text(
            json.dumps(factor_evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        result.update({
            "adjustment_rows": len(factor_rows),
            "adjustment_jsonl": str(factor_path),
            "adjustment_evidence_template": str(factor_evidence_path),
            "adjustment_source_manifest_ids": [adjustment_manifest_id],
        })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-manifest", type=Path, required=True)
    parser.add_argument("--lifecycle-events-manifest", required=True)
    parser.add_argument("--adjustment-manifest")
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--schema-registry", type=Path, default=Path("configs/schemas/registry.yaml"))
    parser.add_argument("--manifest-root", type=Path, default=Path("metadata/manifests"))
    parser.add_argument("--code-version")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    csv_manifest = json.loads(args.csv_manifest.read_text(encoding="utf-8"))
    with MetadataCatalog(args.catalog_path) as catalog:
        result = prepare_inputs(
            catalog=catalog, data_root=args.data_root, csv_manifest=csv_manifest,
            lifecycle_manifest_id=args.lifecycle_events_manifest,
            adjustment_manifest_id=args.adjustment_manifest,
            output_dir=args.output_dir, schema_registry_path=args.schema_registry,
            manifest_root=args.manifest_root, code_version=args.code_version,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
