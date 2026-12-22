"""Evidence-bound publication helpers for suspension/resumption events."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence


def bind_trading_status_events_to_evidence(
    approved_events: Sequence[Mapping[str, Any]],
    evidence_rows_by_source: Mapping[str, Sequence[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """Require every approved event to reference an exact source evidence record."""
    index = defaultdict(list)
    for source, rows in evidence_rows_by_source.items():
        if not isinstance(source, str) or not source.strip():
            raise ValueError("evidence source id must be non-empty")
        for row in rows:
            code, record_id = row.get("security_code"), row.get("source_record_id")
            if not isinstance(code, str) or not isinstance(record_id, str) or not record_id.strip():
                continue
            index[(source, code, record_id)].append(row)

    status_map = {
        "trading_suspended": "suspended",
        "trading_resumed": "resumed",
        "suspended": "suspended",
        "resumed": "resumed",
    }
    output = []
    for position, event in enumerate(approved_events):
        if not isinstance(event, Mapping):
            raise TypeError(f"approved event {position} must be a mapping")
        source = event.get("source")
        code = event.get("security_code")
        record_id = event.get("source_record_id")
        status = status_map.get(str(event.get("status_type") or event.get("event_type") or "").strip().lower())
        if not isinstance(source, str) or not isinstance(code, str) or not isinstance(record_id, str):
            raise ValueError(f"approved event {position} requires source/security_code/source_record_id")
        if status is None:
            raise ValueError(f"approved event {position} has unsupported suspension/resumption type")
        matches = index.get((source, code, record_id), [])
        if not matches:
            raise ValueError(
                f"approved event {position} does not match parent evidence "
                f"({source}, {code}, {record_id})"
            )
        canonical = matches[0]
        evidence_identity_fields = (
            "announcement_date", "source_url", "evidence_text",
            "document_path", "document_sha256",
        )
        if any(
            any(row.get(field) != canonical.get(field) for field in evidence_identity_fields)
            for row in matches[1:]
        ):
            raise ValueError(f"parent evidence identity is ambiguous for source_record_id={record_id}")
        announcement = canonical.get("announcement_date")
        supplied_announcement = event.get("announcement_date")
        if supplied_announcement is not None and announcement is not None:
            if str(supplied_announcement)[:10] != str(announcement)[:10]:
                raise ValueError(f"approved event {position} announcement_date conflicts with parent evidence")
        if event.get("effective_date") is None:
            raise ValueError(f"approved event {position} requires human-reviewed effective_date")
        source_url = event.get("source_url")
        if source_url is not None and canonical.get("source_url") is not None and source_url != canonical.get("source_url"):
            raise ValueError(f"approved event {position} source_url conflicts with parent evidence")
        output.append({
            **dict(event),
            "status_type": status,
            "announcement_date": announcement if announcement is not None else supplied_announcement,
            "source": source,
            "source_record_id": record_id,
        })
    if not output:
        raise ValueError("no approved trading-status events supplied")
    return output
