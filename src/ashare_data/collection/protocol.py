"""Collector contracts and validated collection requests."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping

_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_SECURITY_CODE = re.compile(r"^[0-9A-Za-z]{1,12}\.(SH|SZ|BJ)$")


@dataclass(frozen=True)
class CollectionRequest:
    source_id: str
    dataset_name: str
    run_id: str
    start_date: date | None = None
    end_date: date | None = None
    security_codes: tuple[str, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)
    dataset_version: str = "1.0.0"

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", self.source_id):
            raise ValueError("source_id must be a safe identifier")
        if not isinstance(self.dataset_name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", self.dataset_name):
            raise ValueError("dataset_name must be snake_case")
        if not isinstance(self.run_id, str) or not _RUN_ID.fullmatch(self.run_id):
            raise ValueError("run_id must be 1-80 safe characters")
        if self.start_date is not None and type(self.start_date) is not date:
            raise TypeError("start_date must be a datetime.date value, not datetime")
        if self.end_date is not None and type(self.end_date) is not date:
            raise TypeError("end_date must be a datetime.date value, not datetime")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date cannot be later than end_date")
        if len(set(self.security_codes)) != len(self.security_codes):
            raise ValueError("security_codes must not contain duplicates")
        if any(not _SECURITY_CODE.fullmatch(code) for code in self.security_codes):
            raise ValueError("security_codes must use CODE.SH, CODE.SZ or CODE.BJ format")
        if not isinstance(self.parameters, Mapping):
            raise ValueError("parameters must be a mapping")
        if not isinstance(self.dataset_version, str) or not self.dataset_version.strip():
            raise ValueError("dataset_version must be non-empty")


class BaseCollector(ABC):
    """Implement one source/dataset extraction; return raw records, not normalized rows."""

    source_id: str
    dataset_name: str

    @abstractmethod
    def collect(self, request: CollectionRequest) -> Iterable[Mapping[str, Any]]:
        """Yield source-native records for the bounded request."""
        raise NotImplementedError


class CollectorRegistry:
    """Resolve collectors by the explicit source and dataset pair."""

    def __init__(self) -> None:
        self._collectors: dict[tuple[str, str], BaseCollector] = {}

    def register(self, collector: BaseCollector) -> None:
        key = (collector.source_id, collector.dataset_name)
        if not all(isinstance(value, str) and value for value in key):
            raise ValueError("collector must declare source_id and dataset_name")
        if key in self._collectors:
            raise ValueError(f"collector already registered: {key[0]}/{key[1]}")
        self._collectors[key] = collector

    def resolve(self, source_id: str, dataset_name: str) -> BaseCollector:
        try:
            return self._collectors[(source_id, dataset_name)]
        except KeyError as exc:
            raise KeyError(f"No collector registered for {source_id}/{dataset_name}") from exc

    def registered(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self._collectors))
