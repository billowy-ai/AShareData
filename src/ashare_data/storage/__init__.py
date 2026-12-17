"""Storage primitives for AShareData."""

from .duckdb import DuckDBCatalog
from .parquet import ParquetInfo, read_parquet, scan_parquet, validate_parquet, write_parquet

__all__ = [
    "DuckDBCatalog",
    "ParquetInfo",
    "read_parquet",
    "scan_parquet",
    "validate_parquet",
    "write_parquet",
]
