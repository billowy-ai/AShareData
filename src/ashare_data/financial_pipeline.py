"""RAW to NORMALIZED publication helpers for financial facts."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow as pa

from .financial_mapping import map_tqcenter_financial_rows, map_baostock_financial_rows, map_akshare_financial_rows
from .schema import arrow_schema_for, load_registry


def build_financial_facts_table(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], registry_path,
    validator, run_id: str, collected_at: datetime | None = None,
):
    mapped = map_tqcenter_financial_rows(
        raw_rows, field_map=field_map,
        collected_at=collected_at or datetime.now(timezone.utc),
    )
    schema = arrow_schema_for(load_registry(registry_path), "financial_facts")
    table = pa.Table.from_pylist(mapped, schema=schema)
    report = validator.validate_table("financial_facts", table, run_id=run_id)
    if not report.passed:
        raise ValueError("financial-facts quality validation failed")
    return table, report


def publish_financial_facts_dataset(
    table, *, data_root, manifest_root, catalog, run_id: str,
    schema_registry_path, code_version: str, quality_report,
    raw_manifest_id: str, field_map_version: str,
    requested_fields: Sequence[str], report_type: str,
    source_id: str = "tqcenter",
):
    from .dataset_pipeline import publish_dataset

    dates = table["report_period"].to_pylist()
    return publish_dataset(
        table, dataset_name="financial_facts",
        path=Path(data_root) / "normalized" / "financial_facts" / source_id / f"{run_id}.parquet",
        data_root=data_root, manifest_root=manifest_root, catalog=catalog,
        source_id=source_id, run_id=run_id, dataset_version="1.0.0",
        schema_registry_path=schema_registry_path, code_version=code_version,
        quality_report=quality_report,
        parent_manifest_ids=(raw_manifest_id,),
        min_date=min(dates), max_date=max(dates),
        parameters={
            "field_map_version": field_map_version,
            "requested_fields": list(requested_fields),
            "report_type": report_type,
            "source_id": source_id,
            "available_at_policy": "announcement_date_end_of_day_asia_shanghai",
            "zero_semantics": "preserve_provider_zero_no_null_inference",
        },
    )



def build_baostock_financial_facts_table(
    raw_rows, *, field_map, registry_path, validator, run_id: str,
    collected_at: datetime | None = None,
):
    normalized = map_baostock_financial_rows(
        raw_rows, field_map=field_map,
        collected_at=collected_at or datetime.now(timezone.utc),
    )
    schema = arrow_schema_for(load_registry(registry_path), "financial_facts")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("financial_facts", table, run_id=run_id)
    if not report.passed:
        raise ValueError("BaoStock financial-facts quality validation failed")
    return table, report



def build_akshare_financial_facts_table(
    raw_rows, *, field_map, registry_path, validator, run_id: str,
    collected_at: datetime | None = None,
):
    normalized = map_akshare_financial_rows(
        raw_rows, field_map=field_map,
        collected_at=collected_at or datetime.now(timezone.utc),
    )
    schema = arrow_schema_for(load_registry(registry_path), "financial_facts")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("financial_facts", table, run_id=run_id)
    if not report.passed:
        raise ValueError("AKShare financial-facts quality validation failed")
    return table, report
