"""Reusable, bounded data collection framework."""
from .engine import CollectionEngine, CollectionError, CollectionResult
from .protocol import BaseCollector, CollectionRequest, CollectorRegistry

__all__ = [
    "BaseCollector", "CollectionEngine", "CollectionError", "CollectionRequest",
    "CollectionResult", "CollectorRegistry",
]
