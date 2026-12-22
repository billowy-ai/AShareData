"""Local RAW evidence collector for manually reviewed shareholder events."""
from .trading_status_evidence import LocalTradingStatusEvidenceCollector


class LocalShareholderEventEvidenceCollector(LocalTradingStatusEvidenceCollector):
    dataset_name = "shareholder_event_evidence_raw"
