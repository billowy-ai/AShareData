# DuckDB Catalog and Parquet Query Layer

A1.5 adds a small DuckDB connection/catalog wrapper. DuckDB is the SQL query
engine and metadata database; Parquet remains the authoritative storage format
for normalized and derived datasets.

## Responsibilities

- Open a persistent DuckDB database (default: `metadata/catalog.duckdb`) or
  an in-memory database (`:memory:`).
- Register one or more Parquet files, file lists, or DuckDB-supported glob
  patterns as SQL views.
- Support Hive-style partition discovery by default.
- Query registered views and return results as PyArrow Tables.
- Support bound query parameters.
- Allow callers to execute DDL/DML statements when needed.
- Support explicit close and context-manager lifecycle.

## Non-goals

- Does not import or copy market data into DuckDB tables.
- Does not create dataset manifests, source registries, version records, or
  lineage tables; those are A1.6.
- Does not define collection or normalization workflows.
- Does not decide physical Parquet partitioning beyond reading Hive partition
  columns already encoded in paths.

## API

```python
from ashare_data.storage import DuckDBCatalog

with DuckDBCatalog("metadata/catalog.duckdb") as catalog:
    catalog.register_parquet_view(
        "stock_daily",
        "data/normalized/market/stock_daily/year=*/part-*.parquet",
    )
    result = catalog.query(
        """
        SELECT security_code, trade_date, close
        FROM stock_daily
        WHERE security_code = ?
        ORDER BY trade_date
        """,
        ["600000.SH"],
    )
    rows = result.to_pylist()
```

For multiple files, pass a sequence of paths. The default
`hive_partitioning=True` enables partition columns such as `year=2025` to be
read as columns. `union_by_name=True` allows files with compatible but
differently ordered/extended columns to be combined by column name.

View names are restricted to simple SQL identifiers. Existing views are not
replaced unless `replace=True` is explicitly supplied.

## Storage model

- Parquet files remain the source of truth.
- DuckDB views read Parquet in place; registering a view does not materialize
  the dataset inside the database.
- The DuckDB file stores DuckDB-managed catalog objects and later metadata
  tables, not a second copy of all daily bars.
- Use parameter binding for values in SQL queries. Do not interpolate user
  values into SQL strings.

## Dependencies

DuckDB is a runtime dependency (`duckdb>=1.2.0`). PyArrow is used for the
query result type. Polars remains the lazy DataFrame processing layer.

## Tests

Run:

```bash
python -m pip install -r requirements-dev.txt
PYTHONPATH=src python -m pytest tests/unit/test_duckdb_catalog.py -q
```

The unit tests cover:
- Querying a Parquet file through a registered view.
- Reading multiple Hive-partitioned Parquet files.
- Bound query parameters.
- Invalid view identifiers and empty path lists.
- Closed-connection behavior.

Passing unit tests demonstrate the adapter behavior on the tested runner; they
do not establish full-market data coverage or query performance. Performance
benchmarks belong to F1.8.
