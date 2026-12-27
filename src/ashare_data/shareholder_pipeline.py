"""Build and publish normalized shareholder activity facts."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow as pa

from .schema import arrow_schema_for, load_registry
from .shareholder_mapping import map_tqcenter_gpjy_rows, normalize_akshare_shareholder_count_rows


def build_shareholder_activity_table(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], registry_path, validator,
    run_id: str, collected_at: datetime | None = None,
):
    normalized = map_tqcenter_gpjy_rows(
        raw_rows, field_map=field_map,
        collected_at=collected_at or datetime.now(timezone.utc),
    )
    table = pa.Table.from_pylist(
        normalized, schema=arrow_schema_for(load_registry(registry_path), "shareholder_activity_facts"),
    )
    report = validator.validate_table("shareholder_activity_facts", table, run_id=run_id)
    if not report.passed:
        raise ValueError("shareholder activity quality validation failed")
    return table, report


def publish_shareholder_activity_dataset(
    table, *, data_root, manifest_root, catalog, run_id: str,
    schema_registry_path, code_version: str, quality_report,
    raw_manifest_id: str, field_map_version: str | None = None,
    requested_fields: Sequence[str] = (), source_id: str = "tqcenter",
):
    from .dataset_pipeline import publish_dataset

    dates = table["observation_date"].to_pylist()
    return publish_dataset(
        table, dataset_name="shareholder_activity_facts",
        path=Path(data_root) / "normalized" / "shareholders" / "activity_facts" / source_id / f"{run_id}.parquet",
        data_root=data_root, manifest_root=manifest_root, catalog=catalog,
        source_id=source_id, run_id=run_id, dataset_version="1.0.0",
        schema_registry_path=schema_registry_path, code_version=code_version,
        quality_report=quality_report, parent_manifest_ids=(raw_manifest_id,),
        min_date=min(dates), max_date=max(dates),
        parameters={
            "field_map_version": field_map_version,
            "requested_fields": list(requested_fields),
            "available_at_policy": "source_observation_or_announcement_date_end_of_day_asia_shanghai",
            "provider_values_preserved_before_mapping": True,
            "source_id": source_id,
        },
    )



def build_akshare_shareholder_count_table(
    raw_rows, *, registry_path, validator, run_id: str,
    collected_at: datetime | None = None,
):
    normalized = normalize_akshare_shareholder_count_rows(
        raw_rows, collected_at=collected_at or datetime.now(timezone.utc),
    )
    table = pa.Table.from_pylist(
        normalized, schema=arrow_schema_for(load_registry(registry_path), "shareholder_activity_facts"),
    )
    report = validator.validate_table("shareholder_activity_facts", table, run_id=run_id)
    if not report.passed:
        raise ValueError("AKShare shareholder-count quality validation failed")
    return table, report



def bind_shareholder_events_to_evidence(
    approved_events, evidence_rows_by_source,
):
    """Bind reviewed shareholder events to exact source/security/record evidence."""
    from collections import defaultdict

    index = defaultdict(list)
    for source, rows in evidence_rows_by_source.items():
        for row in rows:
            code, record_id = row.get("security_code"), row.get("source_record_id")
            if isinstance(code, str) and isinstance(record_id, str) and record_id:
                index[(source, code, record_id)].append(row)
    output = []
    for position, event in enumerate(approved_events):
        source, code, record_id = event.get("source"), event.get("security_code"), event.get("source_record_id")
        if not all(isinstance(value, str) and value.strip() for value in (source, code, record_id)):
            raise ValueError(f"shareholder event {position} requires source/security_code/source_record_id")
        matches = index.get((source, code, record_id), [])
        if not matches:
            raise ValueError(f"shareholder event {position} does not match parent evidence")
        canonical = matches[0]
        evidence_identity_fields = (
            "announcement_date", "source_url", "evidence_text",
            "document_path", "document_sha256",
        )
        if any(
            any(row.get(field) != canonical.get(field) for field in evidence_identity_fields)
            for row in matches[1:]
        ):
            raise ValueError(f"ambiguous shareholder evidence for source_record_id={record_id}")
        announcement = canonical.get("announcement_date")
        if announcement is None:
            raise ValueError("parent evidence must include announcement_date")
        if event.get("announcement_date") is not None:
            if str(event["announcement_date"])[:10] != str(announcement)[:10]:
                raise ValueError("shareholder event announcement_date conflicts with parent evidence")
        if event.get("source_url") is not None and canonical.get("source_url") is not None:
            if event["source_url"] != canonical["source_url"]:
                raise ValueError("shareholder event source_url conflicts with parent evidence")
        output.append({**dict(event), "announcement_date": announcement, "source": source})
    if not output:
        raise ValueError("no approved shareholder events supplied")
    return output


def build_shareholder_events_table(
    approved_events, *, evidence_rows_by_source, registry_path, validator,
    run_id: str, collected_at: datetime | None = None, max_rows: int = 100000,
):
    from .shareholders import normalize_shareholder_events
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
        raise ValueError("max_rows must be a positive integer")
    if len(approved_events) > max_rows:
        raise ValueError("approved shareholder event batch exceeds max_rows")
    event_ids = [str(row.get("event_id", "")).strip() for row in approved_events]
    if any(not item for item in event_ids) or len(set(event_ids)) != len(event_ids):
        raise ValueError("shareholder event ids must be present and globally unique")
    bound = bind_shareholder_events_to_evidence(approved_events, evidence_rows_by_source)
    collected = collected_at or datetime.now(timezone.utc)
    normalized = []
    for source in sorted({row["source"] for row in bound}):
        source_rows = [row for row in bound if row["source"] == source]
        normalized.extend(normalize_shareholder_events(
            source_rows, source=source, collected_at=collected,
            max_rows=max_rows,
        ))
    table = pa.Table.from_pylist(
        normalized, schema=arrow_schema_for(load_registry(registry_path), "shareholder_events"),
    )
    report = validator.validate_table("shareholder_events", table, run_id=run_id)
    if not report.passed:
        raise ValueError("shareholder-events quality validation failed")
    return table, report, bound


def publish_shareholder_events_dataset(
    table, *, path, data_root, manifest_root, catalog, run_id,
    schema_registry_path, code_version, quality_report, parent_manifest_ids,
    parameters=None,
):
    from ashare_data.dataset_pipeline import publish_dataset
    dates = table["announcement_date"].to_pylist()
    return publish_dataset(
        table, dataset_name="shareholder_events", path=path,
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
