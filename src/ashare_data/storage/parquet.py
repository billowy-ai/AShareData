"""Atomic Parquet IO helpers using PyArrow and Polars.

NORMALIZED and DERIVED datasets use Parquet with Zstandard compression.
This module deliberately does not implement catalog/manifest management;
those belong to A1.6.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq


@dataclass(frozen=True)
class ParquetInfo:
    """Small metadata snapshot for a Parquet file."""

    path: Path
    rows: int
    row_groups: int
    columns: tuple[str, ...]
    schema: pa.Schema
    compression: str | None


def _as_table(data: pa.Table | pa.RecordBatch) -> pa.Table:
    if isinstance(data, pa.Table):
        return data
    if isinstance(data, pa.RecordBatch):
        return pa.Table.from_batches([data])
    raise TypeError("data must be a pyarrow.Table or pyarrow.RecordBatch")


def write_parquet(
    data: pa.Table | pa.RecordBatch,
    path: str | Path,
    *,
    compression: str = "zstd",
    row_group_size: int | None = None,
    overwrite: bool = False,
) -> Path:
    """Write a Parquet file atomically in the destination directory.

    By default, an existing file is never overwritten. A temporary file is
    written first; publication uses an atomic hard-link operation when
    overwrite=False, or an atomic replace when overwrite=True. The destination
    filesystem must support hard links for the no-overwrite mode.
    """
    table = _as_table(data)
    target = Path(path)
    if target.suffix.lower() != ".parquet":
        raise ValueError("Parquet output path must end with '.parquet'")
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        pq.write_table(
            table,
            temp_path,
            compression=compression,
            row_group_size=row_group_size,
        )
        if overwrite:
            os.replace(temp_path, target)
        else:
            # Atomic and race-safe: fails if target already exists.
            # Do not fall back to a non-atomic check-then-rename sequence.
            os.link(temp_path, target)
            temp_path.unlink()
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return target


def read_parquet(
    path: str | Path,
    *,
    columns: Sequence[str] | None = None,
) -> pa.Table:
    """Read a Parquet file into a PyArrow Table.

    None reads all columns; an explicitly supplied sequence is passed through,
    including an empty sequence.
    """
    selected_columns = list(columns) if columns is not None else None
    return pq.read_table(Path(path), columns=selected_columns)


def scan_parquet(path: str | Path, **kwargs: object) -> pl.LazyFrame:
    """Create a Polars LazyFrame for lazy scans of one or more Parquet files."""
    return pl.scan_parquet(str(path), **kwargs)


def validate_parquet(
    path: str | Path,
    *,
    expected_schema: pa.Schema | None = None,
) -> ParquetInfo:
    """Read file metadata and optionally enforce an expected Arrow schema."""
    source = Path(path)
    parquet_file = pq.ParquetFile(source)
    schema = parquet_file.schema_arrow
    if expected_schema is not None and not schema.equals(
        expected_schema, check_metadata=False
    ):
        raise ValueError(
            f"Parquet schema mismatch for {source}: "
            f"expected {expected_schema}, got {schema}"
        )

    metadata = parquet_file.metadata
    compression_values = {
        metadata.row_group(i).column(j).compression.lower()
        for i in range(metadata.num_row_groups)
        for j in range(metadata.row_group(i).num_columns)
    }
    compression = (
        next(iter(compression_values))
        if len(compression_values) == 1
        else ("mixed" if compression_values else None)
    )
    return ParquetInfo(
        path=source,
        rows=metadata.num_rows,
        row_groups=metadata.num_row_groups,
        columns=tuple(schema.names),
        schema=schema,
        compression=compression,
    )
