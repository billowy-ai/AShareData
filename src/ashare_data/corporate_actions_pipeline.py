"""Application service for multi-source corporate-action reconciliation.

Provider adapters collect provider-native observations. This layer coordinates
mapping, reconciliation, quality gating and the single canonical publication.
It deliberately keeps provider acquisition independent from storage.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Mapping, Protocol, Sequence


class CorporateActionSourceAdapter(Protocol):
    """Minimal adapter contract: return provider-native rows, never canonical rows."""

    source_id: str

    def collect(
        self, security_codes: Sequence[str], *,
        start_date: date, end_date: date, run_id: str,
    ) -> list[Mapping[str, Any]]:
        ...


@dataclass(frozen=True)
class CorporateActionBatch:
    """Immutable multi-provider input batch."""

    records_by_source: Mapping[str, Sequence[Mapping[str, Any]]]

    @property
    def observation_count(self) -> int:
        return sum(len(rows) for rows in self.records_by_source.values())

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(sorted(source for source, rows in self.records_by_source.items() if rows))


class CorporateActionReconciliationPipeline:
    """Single entry point for the corporate-action RAW -> NORMALIZED workflow."""

    def __init__(
        self,
        *,
        source_priority: Mapping[str, int] | None = None,
    ) -> None:
        self.source_priority = dict(source_priority or {})

    def collect(
        self,
        adapters: Mapping[str, CorporateActionSourceAdapter],
        security_codes: Sequence[str], *,
        start_date: date, end_date: date, run_id: str,
    ) -> CorporateActionBatch:
        """Collect from every configured adapter into one reconciliation batch."""
        if not security_codes:
            raise ValueError("security_codes cannot be empty")
        if start_date > end_date:
            raise ValueError("start_date cannot be later than end_date")
        records: dict[str, list[Mapping[str, Any]]] = {}
        for source in sorted(adapters):
            adapter = adapters[source]
            if adapter.source_id != source:
                raise ValueError(
                    f"adapter key {source!r} does not match source_id {adapter.source_id!r}"
                )
            rows = adapter.collect(
                security_codes, start_date=start_date, end_date=end_date,
                run_id=f"{run_id}-{source}",
            )
            records[source] = list(rows)
        return CorporateActionBatch(records)

    def normalize(
        self, batch: CorporateActionBatch, *,
        collected_at: datetime, start_date: date, end_date: date,
    ) -> dict[str, Any]:
        from .corporate_actions_mapping import normalize_reconciled_corporate_action_sources

        return normalize_reconciled_corporate_action_sources(
            {source: list(rows) for source, rows in batch.records_by_source.items()},
            collected_at=collected_at, start_date=start_date, end_date=end_date,
            source_priority=self.source_priority,
        )

    def publish(
        self, batch: CorporateActionBatch, *,
        collected_at: datetime, start_date: date, end_date: date,
        run_id: str, publish_options: Mapping[str, Any],
    ) -> dict[str, Any]:
        from .corporate_actions_mapping import publish_reconciled_corporate_action_batch

        return publish_reconciled_corporate_action_batch(
            {source: list(rows) for source, rows in batch.records_by_source.items()},
            collected_at=collected_at, start_date=start_date, end_date=end_date,
            run_id=run_id, source_priority=self.source_priority,
            **dict(publish_options),
        )
