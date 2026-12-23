"""Dataset-agnostic build, validate and publish pipeline.

Collectors and domain normalizers remain separate. This module accepts already
normalized rows and provides the shared Arrow/quality/Parquet/manifest/catalog
publication path for local full collection and bounded CI samples.
"""
from __future__ import annotations
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
import pyarrow as pa
from .schema import arrow_schema_for, load_registry
from .storage.parquet import write_parquet

def build_dataset_table(records:Iterable[Mapping[str,Any]],*,dataset_name:str,
    registry_path:str|Path,validator,run_id:str,max_rows:int|None=None,
    expected_start_date:date|None=None,expected_end_date:date|None=None):
    if max_rows is not None and max_rows < 1: raise ValueError("max_rows must be positive when provided")
    rows=[]
    for row in records:
        if not isinstance(row,Mapping): raise TypeError("normalized records must be mappings")
        rows.append(dict(row))
        if max_rows is not None and len(rows)>max_rows:
            raise ValueError(f"dataset sample exceeds max_rows={max_rows}")
    if not rows: raise ValueError("cannot build an empty normalized dataset")
    registry=load_registry(registry_path)
    if dataset_name not in registry["datasets"]: raise KeyError(f"unknown dataset: {dataset_name}")
    schema=arrow_schema_for(registry,dataset_name)
    table=pa.Table.from_pylist(rows,schema=schema)
    report=validator.validate_table(dataset_name,table,run_id=run_id,
        expected_start_date=expected_start_date,expected_end_date=expected_end_date)
    # Return failed reports to callers so they can inspect diagnostics. Publication
    # remains guarded by publish_dataset and never writes a failed dataset.
    return table,report

def publish_dataset(table:pa.Table,*,dataset_name:str,path:str|Path,data_root:str|Path,
    manifest_root:str|Path,catalog,source_id:str|None,run_id:str,
    dataset_version:str,schema_registry_path:str|Path,code_version:str,
    quality_report,parent_manifest_ids:Iterable[str]=(),min_date:date|None=None,
    max_date:date|None=None,parameters:dict[str,Any]|None=None):
    from .metadata import build_manifest,file_record,write_manifest
    from .quality import write_quality_report
    if not quality_report.passed:
        failures = "; ".join(
            f"{check.check_id}: {check.message}"
            for check in quality_report.checks if not check.passed
        )
        raise ValueError(f"refusing to publish failed quality report: {failures}")
    if quality_report.dataset_name!=dataset_name or quality_report.run_id!=run_id:
        raise ValueError("quality report does not match dataset/run")
    registry=load_registry(schema_registry_path)
    dataset=registry["datasets"].get(dataset_name)
    if dataset is None: raise KeyError(f"unknown dataset: {dataset_name}")
    if table.schema.names!=list(dataset["fields"]): raise ValueError("table columns do not match registered dataset")
    root=Path(data_root).resolve(); target=Path(path)
    if not target.is_absolute(): target=root/target
    target=target.resolve()
    try: target.relative_to(root)
    except ValueError as exc: raise ValueError("Parquet path must be inside data_root") from exc
    if target.exists():
        # A previous process may have atomically written Parquet and then
        # stopped before quality/manifest/catalog publication. Reuse only an
        # exact, readable artifact; never overwrite or silently adopt another
        # batch's file.
        try:
            from .storage.parquet import read_parquet
            existing = read_parquet(target)
        except Exception as exc:
            raise ValueError(f"existing Parquet artifact is unreadable; refusing recovery: {target}") from exc
        if not existing.schema.equals(table.schema, check_metadata=False) or not existing.equals(table, check_metadata=False):
            raise FileExistsError(f"existing Parquet artifact conflicts with requested dataset: {target}")
    else:
        write_parquet(table,target)
    quality_path=write_quality_report(quality_report,root/"quality_reports")
    # Reuse the immutable report's original check timestamp. A resumed
    # validation may run later, but identical results must yield the same
    # content-addressed manifest.
    persisted_report=json.loads(quality_path.read_text(encoding="utf-8"))
    manifest_collected_at=datetime.fromisoformat(persisted_report["checked_at"])
    files=[file_record(target,root=root,row_count=table.num_rows),
           file_record(quality_path,root=root)]
    manifest=build_manifest(dataset_name=dataset_name,dataset_version=dataset_version,
        layer=dataset["layer"],source_id=source_id,collected_at=quality_report.checked_at,
        run_id=run_id,schema_registry_version=registry["schema_registry_version"],
        code_version=code_version,files=files,row_count=table.num_rows,
        min_date=min_date,max_date=max_date,parent_manifest_ids=tuple(parent_manifest_ids),
        parameters={"quality_report":quality_path.relative_to(root).as_posix(),**(parameters or {})},
        quality_status="passed")
    manifest_path=write_manifest(manifest,manifest_root)
    catalog.register_manifest(manifest,manifest_path=manifest_path)
    return manifest,manifest_path
