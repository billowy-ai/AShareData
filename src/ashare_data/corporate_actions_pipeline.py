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


class AKShareCorporateActionAdapter:
    """AKShare CNINFO historical dividend adapter."""

    source_id = "akshare"

    def collect(self, security_codes, *, start_date, end_date, run_id):
        from .collection.corporate_actions import AKShareDividendHistoryCollector
        from .collection.protocol import CollectionRequest

        request = CollectionRequest(
            source_id=self.source_id, dataset_name="corporate_actions_raw",
            run_id=run_id, security_codes=tuple(security_codes),
        )
        return AKShareDividendHistoryCollector().collect(request)


class BaoStockCorporateActionAdapter:
    """BaoStock annual dividend adapter; annual calls are an API constraint."""

    source_id = "baostock"

    def __init__(self, year_type: str = "operate"):
        if year_type not in {"operate", "report"}:
            raise ValueError("year_type must be operate or report")
        self.year_type = year_type

    def collect(self, security_codes, *, start_date, end_date, run_id):
        from .collection.corporate_actions import BaoStockDividendYearCollector
        from .collection.protocol import CollectionRequest

        collector = BaoStockDividendYearCollector()
        rows = []
        for year in range(start_date.year, end_date.year + 1):
            request = CollectionRequest(
                source_id=self.source_id, dataset_name="corporate_actions_raw",
                run_id=f"{run_id}-{year}", security_codes=tuple(security_codes),
                parameters={"year": year, "year_type": self.year_type},
            )
            rows.extend(collector.collect(request))
        return rows


class TQCenterCorporateActionAdapter:
    """Native or injected TQCenter adapter; client initialization remains lazy."""

    source_id = "tqcenter"

    def __init__(self, get_divid_factors=None, *, initialize_path=None):
        if get_divid_factors is not None and not callable(get_divid_factors):
            raise TypeError("get_divid_factors must be callable")
        self.get_divid_factors = get_divid_factors
        self.initialize_path = initialize_path

    def collect(self, security_codes, *, start_date, end_date, run_id):
        from .collection.corporate_actions import TQCenterDividendCollector
        from .collection.protocol import CollectionRequest

        collector = TQCenterDividendCollector(
            self.get_divid_factors, initialize_path=self.initialize_path,
        )
        rows = []
        codes = tuple(security_codes)
        for offset in range(0, len(codes), 10):
            batch = codes[offset:offset + 10]
            request = CollectionRequest(
                source_id=self.source_id, dataset_name="corporate_actions_raw",
                run_id=f"{run_id[:65]}-batch-{offset // 10 + 1}",
                start_date=start_date, end_date=end_date,
                security_codes=batch,
            )
            rows.extend(collector.collect(request))
        return rows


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

    @staticmethod
    def default_adapters(
        *, baostock_year_type: str = "operate",
        tq_get_divid_factors=None,
        tq_include: bool = False,
        tq_initialize_path=None,
    ) -> dict[str, CorporateActionSourceAdapter]:
        """Construct supported adapters; native TQCenter is opt-in and lazy."""
        adapters: dict[str, CorporateActionSourceAdapter] = {
            "akshare": AKShareCorporateActionAdapter(),
            "baostock": BaoStockCorporateActionAdapter(baostock_year_type),
        }
        if tq_get_divid_factors is not None or tq_include:
            adapters["tqcenter"] = TQCenterCorporateActionAdapter(
                tq_get_divid_factors, initialize_path=tq_initialize_path,
            )
        return adapters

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

    def collect_and_publish(
        self,
        adapters: Mapping[str, CorporateActionSourceAdapter],
        security_codes: Sequence[str], *,
        start_date: date, end_date: date, collected_at: datetime,
        run_id: str, publish_options: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Execute the complete multi-source collection and canonical publication.

        All configured providers are collected before reconciliation. This is
        the production path: callers must not publish each provider separately
        when the goal is a single cross-source fact set.
        """
        batch = self.collect(
            adapters, security_codes, start_date=start_date,
            end_date=end_date, run_id=run_id,
        )
        if batch.observation_count == 0:
            return {
                "status": "no_source_rows",
                "sources": batch.sources,
                "security_count": len(security_codes),
                "source_observation_count": 0,
                "normalized_manifest": None,
            }
        result = self.publish(
            batch, collected_at=collected_at, start_date=start_date,
            end_date=end_date, run_id=run_id,
            publish_options=publish_options,
        )
        result["collected_sources"] = list(batch.sources)
        result["security_count"] = len(security_codes)
        return result
