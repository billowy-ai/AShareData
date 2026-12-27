"""Import externally collected exchange/CNINFO evidence as immutable RAW records."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest


class LocalTradingStatusEvidenceCollector(BaseCollector):
    dataset_name = "trading_status_evidence_raw"

    def __init__(self, source_id: str = "cninfo"):
        if source_id not in {"cninfo", "exchange_sse", "exchange_szse"}:
            raise ValueError("source_id must be cninfo, exchange_sse, or exchange_szse")
        self.source_id = source_id

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match local trading-status evidence collector")
        input_path = Path(request.parameters.get("input_path", ""))
        if not input_path.is_file():
            raise FileNotFoundError(input_path)
        seen = set()
        allowed_codes = set(request.security_codes)
        count = 0
        for line_number, line in enumerate(input_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"evidence line {line_number} must be a JSON object")
            required = ("security_code", "source_record_id", "announcement_date", "source_url")
            missing = [key for key in required if not row.get(key)]
            if missing:
                raise ValueError(f"evidence line {line_number} missing fields: {missing}")
            raw_code = str(row["security_code"]).upper()
            if "." not in raw_code:
                raise ValueError(f"evidence line {line_number} security_code must include exchange suffix")
            base, exchange = raw_code.rsplit(".", 1)
            code = security_code(base, exchange)
            if allowed_codes and code not in allowed_codes:
                raise ValueError(f"evidence line {line_number} security is outside request scope: {code}")
            announcement = date.fromisoformat(str(row["announcement_date"])[:10])
            if not request.start_date <= announcement <= request.end_date:
                raise ValueError(f"evidence line {line_number} announcement_date outside request range")
            if not isinstance(row.get("source_url"), str) or not row["source_url"].strip():
                raise ValueError(f"evidence line {line_number} source_url must be non-empty")
            if not (row.get("evidence_text") or row.get("document_path") or row.get("document_sha256")):
                raise ValueError(f"evidence line {line_number} requires text, document_path or document_sha256")
            key = (code, str(row["source_record_id"]))
            if key in seen:
                raise ValueError(f"duplicate evidence identity in input: {key}")
            seen.add(key)
            count += 1
            yield {
                **row,
                "security_code": code,
                "source_id": request.source_id,
                "source_endpoint": "manual_external_evidence_import",
                "imported_at": request.parameters.get("imported_at"),
            }
        if count == 0:
            raise ValueError("trading-status evidence input is empty")
