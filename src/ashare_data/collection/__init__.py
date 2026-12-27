"""Reusable, bounded data collection framework."""
from .protocol import BaseCollector, CollectionRequest, CollectorRegistry

__all__ = [
    "BaseCollector", "CollectionEngine", "CollectionError", "CollectionRequest",
    "CollectionResult", "CollectorRegistry",
]


def __getattr__(name):
    # Native read-only adapters do not need the DuckDB-backed catalog.
    if name in {"CollectionEngine", "CollectionError", "CollectionResult"}:
        from . import engine
        return getattr(engine, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
