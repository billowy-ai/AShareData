"""Human-reviewed security-event publication bound to source announcements."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

import pyarrow as pa

from .security_events import normalize_security_events
from .schema import arrow_schema_for, load_registry


def bind_security_events_to_announcements(
    event_records: Sequence[Mapping[str, Any]],
    announcement_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Bind approved event semantics to exact CNINFO announcement evidence."""
    evidence = defaultdict(list)
    for row in announcement_rows:
        code, record_id = row.get("security_code"), row.get("source_record_id")
        if not isinstance(code, str) or not isinstance(record_id, str) or not record_id:
            raise ValueError("parent announcement is missing security_code/source_record_id")
        evidence[(code, record_id)].append(row)

    bound = []
    for index, event in enumerate(event_records):
        if not isinstance(event, Mapping):
            raise TypeError(f"approved event {index} must be a mapping")
        code, record_id = event.get("security_code"), event.get("source_record_id")
        if not isinstance(code, str) or not isinstance(record_id, str) or not record_id:
            raise ValueError(f"approved event {index} requires security_code/source_record_id")
        matches = evidence.get((code, record_id), [])
        if not matches:
            if any(key[1] == record_id for key in evidence):
                raise ValueError(f"announcement {record_id} security_code does not match")
            raise ValueError(f"source_record_id {record_id} was not found in parent announcements")
        canonical = matches[0]
        evidence_identity_fields = (
            "announcement_date", "announced_at", "source_url",
            "evidence_text", "document_path", "document_sha256",
        )
        if any(
            any(item.get(field) != canonical.get(field) for field in evidence_identity_fields)
            for item in matches[1:]
        ):
            raise ValueError(f"parent announcement identity is ambiguous: {record_id}")
        for field in ("announcement_date", "announced_at", "source_url"):
            supplied = event.get(field)
            if supplied is not None and supplied != canonical.get(field):
                raise ValueError(f"approved event {index} {field} conflicts with parent announcement")
        bound.append({
            **dict(event),
            "announcement_date": canonical["announcement_date"],
            "announced_at": canonical["announced_at"],
            "source_url": canonical["source_url"],
        })
    if not bound:
        raise ValueError("no approved security events supplied")
    return bound


def build_security_events_table(
    event_records: Sequence[Mapping[str, Any]], *,
    announcement_rows: Sequence[Mapping[str, Any]],
    registry_path, validator, run_id: str,
    collected_at: datetime | None = None, max_rows: int = 1_000_000,
):
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
        raise ValueError("max_rows must be a positive integer")
    if len(event_records) > max_rows:
        raise ValueError(f"security-event batch exceeds max_rows={max_rows}")
    bound = bind_security_events_to_announcements(event_records, announcement_rows)
    normalized = normalize_security_events(
        bound, source="cninfo",
        collected_at=collected_at or datetime.now(timezone.utc),
        max_rows=max_rows,
    )
    schema = arrow_schema_for(load_registry(registry_path), "security_events")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("security_events", table, run_id=run_id)
    if not report.passed:
        raise ValueError("security-event quality validation failed")
    return table, report


def publish_security_events_dataset(
    table, *, data_root, manifest_root, catalog, run_id: str,
    schema_registry_path, code_version: str, quality_report,
    parent_manifest_ids: Sequence[str], parameters: Mapping[str, Any] | None = None,
):
    from pathlib import Path
    from .dataset_pipeline import publish_dataset

    root = Path(data_root)
    dates = table["announcement_date"].to_pylist()
    return publish_dataset(
        table, dataset_name="security_events",
        path=root / "normalized" / "events" / "security_events" / f"{run_id}.parquet",
        data_root=root, manifest_root=manifest_root, catalog=catalog,
        source_id="cninfo", run_id=run_id, dataset_version="1.0.0",
        schema_registry_path=schema_registry_path, code_version=code_version,
        quality_report=quality_report,
        parent_manifest_ids=tuple(sorted(set(parent_manifest_ids))),
        min_date=min(dates), max_date=max(dates),
        parameters={
            "approval_policy": "human_reviewed_announcement_linked",
            "event_semantics_inferred_from_title": False,
            **dict(parameters or {}),
        },
    )
