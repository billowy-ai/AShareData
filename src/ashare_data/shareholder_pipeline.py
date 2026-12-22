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
