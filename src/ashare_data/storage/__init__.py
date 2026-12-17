"""Storage primitives for AShareData.

Exports are loaded lazily so importing one storage submodule does not require
every optional storage backend to be installed.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "DuckDBCatalog": (".duckdb", "DuckDBCatalog"),
    "LayoutReport": (".layout", "LayoutReport"),
    "default_layout_paths": (".layout", "default_layout_paths"),
    "initialize_layout": (".layout", "initialize_layout"),
    "load_layout_config": (".layout", "load_layout_config"),
    "validate_layout": (".layout", "validate_layout"),
    "ParquetInfo": (".parquet", "ParquetInfo"),
    "read_parquet": (".parquet", "read_parquet"),
    "scan_parquet": (".parquet", "scan_parquet"),
    "validate_parquet": (".parquet", "validate_parquet"),
    "write_parquet": (".parquet", "write_parquet"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    """Load the requested storage backend on first attribute access."""
    try:
        module_name, attribute_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
    value = getattr(import_module(module_name, __name__), attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
