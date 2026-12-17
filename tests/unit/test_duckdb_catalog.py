from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ashare_data.storage.duckdb import DuckDBCatalog


def _write_parquet(path: Path, rows: list[tuple[str, int]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table(
        {
            "security_code": [row[0] for row in rows],
            "volume": [row[1] for row in rows],
        }
    )
    pq.write_table(table, path, compression="zstd")
    return path


def test_register_and_query_parquet_without_importing_data(tmp_path: Path) -> None:
    parquet_path = _write_parquet(
        tmp_path / "stock_daily.parquet",
        [("600000.SH", 1000), ("000001.SZ", 2500)],
    )
    database_path = tmp_path / "metadata" / "catalog.duckdb"

    with DuckDBCatalog(database_path) as catalog:
        catalog.register_parquet_view("stock_daily", parquet_path)
        result = catalog.query(
            "SELECT security_code, volume FROM stock_daily ORDER BY security_code"
        )

    assert result.to_pylist() == [
        {"security_code": "000001.SZ", "volume": 2500},
        {"security_code": "600000.SH", "volume": 1000},
    ]
    assert database_path.exists()
    assert not list(tmp_path.glob("*.duckdb.wal"))


def test_register_multiple_hive_partitioned_files(tmp_path: Path) -> None:
    first = _write_parquet(
        tmp_path / "year=2024" / "part-1.parquet",
        [("600000.SH", 100)],
    )
    second = _write_parquet(
        tmp_path / "year=2025" / "part-2.parquet",
        [("600000.SH", 200)],
    )

    with DuckDBCatalog(":memory:") as catalog:
        catalog.register_parquet_view("daily", [first, second])
        result = catalog.query(
            "SELECT year, SUM(volume) AS total_volume "
            "FROM daily GROUP BY year ORDER BY year"
        )

    assert result.to_pylist() == [
        {"year": 2024, "total_volume": 100},
        {"year": 2025, "total_volume": 200},
    ]


def test_query_supports_bound_parameters(tmp_path: Path) -> None:
    path = _write_parquet(
        tmp_path / "stock_daily.parquet",
        [("600000.SH", 1000), ("000001.SZ", 2500)],
    )
    with DuckDBCatalog(":memory:") as catalog:
        catalog.register_parquet_view("daily", path)
        result = catalog.query(
            "SELECT volume FROM daily WHERE security_code = ?",
            ["600000.SH"],
        )

    assert result.to_pylist() == [{"volume": 1000}]


def test_invalid_view_name_is_rejected() -> None:
    with DuckDBCatalog(":memory:") as catalog:
        with pytest.raises(ValueError, match="simple SQL identifier"):
            catalog.register_parquet_view("daily; DROP TABLE x", "sample.parquet")


def test_empty_path_list_is_rejected() -> None:
    with DuckDBCatalog(":memory:") as catalog:
        with pytest.raises(ValueError, match="at least one"):
            catalog.register_parquet_view("daily", [])


def test_closed_catalog_rejects_queries() -> None:
    catalog = DuckDBCatalog(":memory:")
    catalog.close()

    with pytest.raises(RuntimeError, match="closed"):
        catalog.query("SELECT 1")
