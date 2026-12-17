"""DuckDB query catalog for Parquet-backed datasets.

The catalog queries Parquet in place. It does not import or duplicate the
underlying market data into DuckDB tables.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

import duckdb
import pyarrow as pa

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DuckDBCatalog:
    """Manage a DuckDB connection and register Parquet datasets as views."""

    def __init__(
        self,
        database_path: str | Path = "metadata/catalog.duckdb",
        *,
        read_only: bool = False,
    ) -> None:
        raw_path = str(database_path)
        if raw_path != ":memory:" and not read_only:
            Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.database_path = raw_path
        self._connection = duckdb.connect(raw_path, read_only=read_only)
        self._closed = False

    def register_parquet_view(
        self,
        view_name: str,
        paths: str | Path | Sequence[str | Path],
        *,
        hive_partitioning: bool = True,
        union_by_name: bool = True,
        replace: bool = False,
    ) -> None:
        """Register one or more Parquet files/globs as a SQL view.

        Paths are passed to DuckDB's Parquet reader; data remains in Parquet.
        """
        self._ensure_open()
        if not _IDENTIFIER.fullmatch(view_name):
            raise ValueError(
                "view_name must be a simple SQL identifier "
                "(letters, digits and underscores; no leading digit)"
            )

        if isinstance(paths, (str, Path)):
            normalized_paths = str(paths)
        else:
            normalized_paths = [str(path) for path in paths]
            if not normalized_paths:
                raise ValueError("paths must contain at least one Parquet path")

        relation = self._connection.read_parquet(
            normalized_paths,
            hive_partitioning=hive_partitioning,
            union_by_name=union_by_name,
        )
        relation.create_view(view_name, replace=replace)

    def query(
        self,
        sql: str,
        parameters: Sequence[object] | dict[str, object] | None = None,
    ) -> pa.Table:
        """Execute a read query and return its result as a PyArrow Table."""
        self._ensure_open()
        cursor = (
            self._connection.execute(sql)
            if parameters is None
            else self._connection.execute(sql, parameters)
        )
        # DuckDB 2.x exposes to_arrow_table(); older releases expose the
        # fetch_arrow_table() spelling. Support both API generations.
        to_arrow_table = getattr(cursor, "to_arrow_table", None)
        if callable(to_arrow_table):
            return to_arrow_table()
        fetch_arrow_table = getattr(cursor, "fetch_arrow_table", None)
        if callable(fetch_arrow_table):
            return fetch_arrow_table()
        raise RuntimeError(
            "Installed DuckDB version does not expose an Arrow result conversion API"
        )

    def execute(
        self,
        sql: str,
        parameters: Sequence[object] | dict[str, object] | None = None,
    ) -> None:
        """Execute a SQL statement that does not need a returned result."""
        self._ensure_open()
        if parameters is None:
            self._connection.execute(sql)
        else:
            self._connection.execute(sql, parameters)

    def close(self) -> None:
        """Close the underlying DuckDB connection."""
        if not self._closed:
            self._connection.close()
            self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("DuckDBCatalog is closed")

    def __enter__(self) -> DuckDBCatalog:
        self._ensure_open()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
