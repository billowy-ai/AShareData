"""Normalize a bounded raw security sample into a validated Parquet artifact."""
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa

from .collection.security_master import normalize_record
from .schema import arrow_schema_for, load_registry
from .storage.parquet import write_parquet


def build_security_table(records, *, source, columns, registry_path,
                         validator, run_id, collected_at=None, status="unknown"):
    """Return a validated table and report; never fetch data."""
    from itertools import islice
    rows = list(islice(records, 11))
    if not 1 <= len(rows) <= 10:
        raise ValueError("expected 1..10 raw records")
    now = collected_at or datetime.now(timezone.utc)
    normalized = [normalize_record(row, source=source, columns=columns,
                                   collected_at=now, status=status) for row in rows]
    schema = arrow_schema_for(load_registry(registry_path), "security_master")
    table = pa.Table.from_pylist(normalized, schema=schema)
    report = validator.validate_table("security_master", table, run_id=run_id)
    if not report.passed:
        raise ValueError("security master quality validation failed")
    return table, report


def publish_security_table(table, path: str | Path):
    return write_parquet(table, path)
