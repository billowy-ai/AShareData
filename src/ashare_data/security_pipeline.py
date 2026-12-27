"""Normalize a bounded raw security sample into a validated Parquet artifact."""
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa

from .collection.security_master import normalize_record
from .schema import arrow_schema_for, load_registry
from .storage.parquet import write_parquet


def build_security_table(records, *, source, columns, registry_path,
                         validator, run_id, collected_at=None, status="unknown",
                         security_type="unknown"):
    """Return a validated table and report; never fetch data."""
    from itertools import islice
    rows = list(islice(records, 11))
    if not 1 <= len(rows) <= 10:
        raise ValueError("expected 1..10 raw records")
    now = collected_at or datetime.now(timezone.utc)
    normalized = [normalize_record(row, source=source, columns=columns,
                                   collected_at=now, status=status,
                                   security_type=security_type) for row in rows]
    schema = arrow_schema_for(load_registry(registry_path), "security_master")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("security_master", table, run_id=run_id)
    if not report.passed:
        raise ValueError("security master quality validation failed")
    return table, report


def publish_security_table(table, path: str | Path):
    return write_parquet(table, path)


def publish_security_dataset(
    table, *, path: str | Path, data_root: str | Path, manifest_root: str | Path,
    catalog, source_id: str, run_id: str, dataset_version: str,
    schema_registry_version: str, code_version: str, quality_report,
    parent_manifest_ids=(), parameters=None,
):
    """Publish Parquet plus quality evidence and register an immutable manifest.

    The caller supplies an already-open MetadataCatalog and a passed quality
    report. This function performs no collection and never overwrites outputs.
    """
    from ashare_data.metadata import build_manifest, file_record, write_manifest
    from ashare_data.quality import write_quality_report

    if not quality_report.passed:
        raise ValueError("refusing to publish a dataset with failed quality checks")
    if quality_report.dataset_name != "security_master" or quality_report.run_id != run_id:
        raise ValueError("quality report does not match security master run")

    data_root = Path(data_root)
    target = Path(path)
    try:
        target.resolve().relative_to(data_root.resolve())
    except ValueError as exc:
        raise ValueError("Parquet path must be inside data_root") from exc

    publish_security_table(table, target)
    quality_path = write_quality_report(quality_report, data_root / "quality_reports")
    files = [
        file_record(target, root=data_root, row_count=table.num_rows),
        file_record(quality_path, root=data_root),
    ]
    manifest = build_manifest(
        dataset_name="security_master", dataset_version=dataset_version,
        layer="NORMALIZED", source_id=source_id,
        collected_at=quality_report.checked_at, run_id=run_id,
        schema_registry_version=schema_registry_version, code_version=code_version,
        files=files, row_count=table.num_rows, quality_status="passed",
        parent_manifest_ids=tuple(parent_manifest_ids),
        parameters={
            "quality_report": quality_path.relative_to(data_root).as_posix(),
            **dict(parameters or {}),
        },
    )
    manifest_path = write_manifest(manifest, manifest_root)
    catalog.register_manifest(manifest, manifest_path=manifest_path)
    return manifest, manifest_path



def build_lifecycle_event_table(
    records_by_source, *, registry_path, validator, run_id,
):
    """Normalize provider-native lifecycle rows into the shared event schema.

    records_by_source is a mapping of source_id to iterable raw records. It
    preserves source-specific observations; conflicting dates are not silently
    reconciled or overwritten.
    """
    from collections import defaultdict
    from datetime import date
    from ashare_data.security_lifecycle import (
        build_akshare_delisting_events, build_baostock_lifecycle_events,
        build_tqcenter_lifecycle_events,
    )

    events = []
    for source, records in records_by_source.items():
        for record in records:
            if source == "tqcenter":
                events.extend(build_tqcenter_lifecycle_events(
                    record, source_record_id=record.get("security_code"),
                ))
            elif source == "baostock":
                events.extend(build_baostock_lifecycle_events(
                    record, source_record_id=record.get("code"),
                ))
            elif source == "akshare":
                events.extend(build_akshare_delisting_events(
                    record, source_record_id=record.get("原公司代码") or record.get("证券代码"),
                ))
            else:
                raise ValueError(f"unsupported lifecycle source: {source}")

    unique = {}
    for event in events:
        unique[event["event_id"]] = event
    normalized = list(unique.values())
    normalized.sort(key=lambda row: (
        row["security_code"], row["event_type"], row["event_date"], row["source"],
    ))

    by_fact = defaultdict(list)
    for row in normalized:
        by_fact[(row["security_code"], row["event_type"])].append(row)
    conflicts = []
    for (code, event_type), rows in by_fact.items():
        dates = sorted({row["event_date"].isoformat() for row in rows})
        if len(dates) > 1:
            conflicts.append({
                "security_code": code, "event_type": event_type,
                "source_dates": dates,
                "sources": sorted({row["source"] for row in rows}),
            })

    schema = arrow_schema_for(load_registry(registry_path), "security_lifecycle_events")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("security_lifecycle_events", table, run_id=run_id)
    if not report.passed:
        raise ValueError("security lifecycle quality validation failed")
    return table, report, conflicts


def publish_lifecycle_event_dataset(
    table, *, path, data_root, manifest_root, catalog, run_id,
    schema_registry_version, code_version, quality_report,
    parent_manifest_ids=(), parameters=None,
):
    """Publish lifecycle events with immutable RAW lineage and quality evidence."""
    from datetime import timezone
    from ashare_data.metadata import build_manifest, file_record, write_manifest
    from ashare_data.quality import write_quality_report

    if not quality_report.passed:
        raise ValueError("refusing to publish lifecycle events with failed quality checks")
    if quality_report.dataset_name != "security_lifecycle_events" or quality_report.run_id != run_id:
        raise ValueError("quality report does not match lifecycle event run")
    data_root, target = Path(data_root), Path(path)
    try:
        target.resolve().relative_to(data_root.resolve())
    except ValueError as exc:
        raise ValueError("Parquet path must be inside data_root") from exc

    write_parquet(table, target)
    quality_path = write_quality_report(quality_report, data_root / "quality_reports")
    files = [
        file_record(target, root=data_root, row_count=table.num_rows),
        file_record(quality_path, root=data_root),
    ]
    dates = table["event_date"].to_pylist()
    manifest = build_manifest(
        dataset_name="security_lifecycle_events", dataset_version="1.0.0",
        layer="NORMALIZED", source_id=None,
        collected_at=quality_report.checked_at, run_id=run_id,
        schema_registry_version=schema_registry_version, code_version=code_version,
        files=files, row_count=table.num_rows,
        min_date=min(dates) if dates else None, max_date=max(dates) if dates else None,
        parent_manifest_ids=tuple(sorted(set(parent_manifest_ids))),
        parameters={
            "quality_report": quality_path.relative_to(data_root).as_posix(),
            **dict(parameters or {}),
        },
        quality_status="passed",
    )
    manifest_path = write_manifest(manifest, manifest_root)
    catalog.register_manifest(manifest, manifest_path=manifest_path)
    return manifest, manifest_path



def build_trading_status_event_table(
    records: list[dict], *, registry_path, validator, run_id,
    collected_at=None, max_rows=1_000_000,
):
    """Normalize externally reviewed suspension/resumption evidence.

    No provider is inferred here: each row must carry its actual source and
    source_record_id. This keeps unverified provider coverage out of D02.
    """
    from collections import defaultdict
    from datetime import datetime, timezone
    from ashare_data.calendar import normalize_trading_status_events

    if not records:
        raise ValueError("no approved trading-status evidence supplied")
    if len(records) > max_rows:
        raise ValueError(f"trading-status input exceeds max_rows={max_rows}")
    grouped = defaultdict(list)
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise TypeError(f"trading-status record {index} must be an object")
        source = record.get("source")
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f"trading-status record {index} is missing source")
        source_record_id = record.get("source_record_id")
        if not isinstance(source_record_id, str) or not source_record_id.strip():
            raise ValueError(f"trading-status record {index} is missing source_record_id")
        grouped[source].append(record)
    timestamp = collected_at or datetime.now(timezone.utc)
    normalized = []
    for source in sorted(grouped):
        normalized.extend(normalize_trading_status_events(
            grouped[source], source=source, collected_at=timestamp,
            max_rows=max_rows,
        ))
    normalized.sort(key=lambda row: (
        row["security_code"], row["effective_date"], row["status_type"],
        row["source"], row["event_id"],
    ))
    schema = arrow_schema_for(load_registry(registry_path), "trading_status_events")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("trading_status_events", table, run_id=run_id)
    if not report.passed:
        raise ValueError("trading-status event quality validation failed")
    return table, report


def publish_trading_status_event_dataset(
    table, *, path, data_root, manifest_root, catalog, run_id,
    schema_registry_path, code_version, quality_report,
    parent_manifest_ids, parameters=None,
):
    """Publish status events through the shared immutable dataset pipeline."""
    from ashare_data.dataset_pipeline import publish_dataset
    dates = table["effective_date"].to_pylist()
    return publish_dataset(
        table, dataset_name="trading_status_events", path=path,
        data_root=data_root, manifest_root=manifest_root, catalog=catalog,
        source_id=None, run_id=run_id, dataset_version="1.0.0",
        schema_registry_path=schema_registry_path, code_version=code_version,
        quality_report=quality_report,
        parent_manifest_ids=tuple(sorted(set(parent_manifest_ids))),
        min_date=min(dates), max_date=max(dates),
        parameters={
            "evidence_policy": "externally_reviewed_source_records_only",
            "source_coverage_claimed": False,
            **dict(parameters or {}),
        },
    )
