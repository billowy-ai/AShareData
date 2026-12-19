"""Human-approved promotion of CNINFO candidates into normalized event records."""
from __future__ import annotations

import re
from datetime import datetime
from hashlib import sha256
from typing import Any, Mapping

from ..security_events import normalize_security_events

_REQUIRED_DATE_ROLES = {
    "risk_warning_applied": "risk_warning_effective_date_candidate",
    "risk_warning_changed": "risk_warning_effective_date_candidate",
    "risk_warning_removed": "risk_warning_effective_date_candidate",
    "trading_suspended": "trading_suspension_date_candidate",
    "trading_resumed": "trading_resumption_date_candidate",
    "delisting_risk": "delisting_arrangement_date_candidate",
    "delisting": "delisting_date_candidate",
}


def _aware_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def approve_cninfo_event_candidates(
    candidates: Mapping[str, Any],
    review: Mapping[str, Any],
) -> dict[str, Any]:
    """Promote only explicitly approved candidates with role-matched date evidence.

    This function creates normalized event records for review/export only. It never
    writes to DuckDB, Parquet, or the authoritative RT validation ledger.
    """
    if not isinstance(candidates, Mapping) or not isinstance(review, Mapping):
        raise TypeError("candidates and review must be mappings")
    if candidates.get("no_automatic_event_publish") is not True:
        raise ValueError("candidate package is missing the no-automatic-publish guard")
    if review.get("review_schema_version") != "1.0.0":
        raise ValueError("unsupported event review schema version")
    announcement_id = str(candidates.get("announcement_id", "")).strip()
    security = str(candidates.get("security_code", "")).strip().upper()
    if not announcement_id or not security:
        raise ValueError("candidate announcement_id and security_code are required")
    if review.get("announcement_id") != announcement_id or review.get("security_code") != security:
        raise ValueError("review identity does not match candidate package")
    reviewer = str(review.get("reviewer", "")).strip()
    if not reviewer:
        raise ValueError("reviewer is required")
    reviewed_at = _aware_datetime(review.get("reviewed_at"), "reviewed_at")
    decisions = review.get("decisions")
    event_candidates = candidates.get("candidate_events")
    date_evidence = candidates.get("date_evidence")
    if not isinstance(decisions, list) or not isinstance(event_candidates, list) or not isinstance(date_evidence, list):
        raise ValueError("decisions, candidate_events and date_evidence must be arrays")

    candidate_by_id = {str(item.get("candidate_id")): item for item in event_candidates
                       if isinstance(item, Mapping) and item.get("candidate_id")}
    evidence_by_id = {str(item.get("date_evidence_id")): item for item in date_evidence
                      if isinstance(item, Mapping) and item.get("date_evidence_id")}
    if len(candidate_by_id) != len(event_candidates) or len(evidence_by_id) != len(date_evidence):
        raise ValueError("candidate or date-evidence IDs are missing or duplicated")

    document_sha = candidates.get("document_sha256")
    if not isinstance(document_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", document_sha):
        raise ValueError("a 64-character document_sha256 reference is required for approval")
    if review.get("document_sha256") != document_sha:
        raise ValueError("review document_sha256 does not match candidate package")
    document_text_sha = candidates.get("document_text_sha256")
    if not isinstance(document_text_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", document_text_sha):
        raise ValueError("a 64-character document_text_sha256 reference is required for approval")
    if review.get("document_text_sha256") != document_text_sha:
        raise ValueError("review document_text_sha256 does not match candidate package")
    source_record_id = str(candidates.get("source_record_id", "")).strip()
    source_url = str(candidates.get("source_url", "")).strip()
    if not source_record_id or not source_url:
        raise ValueError("source_record_id and source_url are required for approval")

    seen_decisions = set()
    audit, event_inputs, approved_provenance = [], [], []
    for index, item in enumerate(decisions):
        if not isinstance(item, Mapping):
            raise TypeError(f"review decision {index} must be an object")
        candidate_id = str(item.get("candidate_id", "")).strip()
        if not candidate_id or candidate_id not in candidate_by_id:
            raise ValueError(f"review decision {index} references an unknown candidate_id")
        if candidate_id in seen_decisions:
            raise ValueError("duplicate review decision for candidate_id")
        seen_decisions.add(candidate_id)
        decision = item.get("decision")
        if decision not in {"approve", "reject", "defer"}:
            raise ValueError(f"review decision {index} must be approve, reject or defer")
        note = str(item.get("reviewer_note", "")).strip()
        if not note:
            raise ValueError(f"review decision {index} requires reviewer_note")
        candidate = candidate_by_id[candidate_id]
        if candidate.get("requires_manual_review") is not True:
            raise ValueError("candidate is missing its manual-review guard")
        if candidate.get("claim_status") not in {"asserted", "conditional"}:
            raise ValueError("candidate claim_status is invalid")
        date_evidence_id = item.get("effective_date_evidence_id")
        effective_date = None
        if decision == "approve":
            if candidates.get("document_text_status") != "extracted" or candidates.get("document_text_truncated") is not False:
                raise ValueError("approval requires complete extracted text; OCR-required or truncated text cannot be approved")
            event_type = candidate.get("event_type_candidate")
            required_role = _REQUIRED_DATE_ROLES.get(event_type)
            if required_role is None:
                raise ValueError(f"candidate event type is not eligible for approval: {event_type}")
            evidence = evidence_by_id.get(str(date_evidence_id))
            if evidence is None:
                raise ValueError(f"review decision {index} requires a valid effective_date_evidence_id")
            roles = evidence.get("date_roles")
            if (evidence.get("requires_manual_review") is not True
                    or not isinstance(evidence.get("context"), str) or not evidence.get("context").strip()
                    or not isinstance(evidence.get("matched_text"), str) or not evidence.get("matched_text").strip()):
                raise ValueError("date evidence is missing its manual-review text context")
            if not isinstance(roles, list) or required_role not in roles:
                raise ValueError(f"date evidence does not support {event_type}")
            effective_date = evidence.get("date_candidate")
            if not isinstance(effective_date, str):
                raise ValueError("date evidence candidate must be an ISO date string")
            conditional = candidate.get("claim_status") == "conditional"
            confirmed = item.get("confirm_conditional_claim", False)
            if not isinstance(confirmed, bool):
                raise ValueError("confirm_conditional_claim must be boolean")
            if conditional and not confirmed:
                raise ValueError("conditional title candidate requires explicit reviewer confirmation")
            revision_id = sha256(
                f"{announcement_id}|{candidate_id}|{reviewer}|{reviewed_at.isoformat()}".encode("utf-8")
            ).hexdigest()
            announced_at = candidates.get("announced_at")
            if isinstance(announced_at, str) and announced_at:
                announced_at = _aware_datetime(announced_at, "announced_at")
            event_inputs.append({
                "security_code": security, "event_type": event_type,
                "event_subtype": candidate.get("event_subtype_candidate"),
                "announcement_date": candidates.get("announcement_date"),
                "announced_at": announced_at, "effective_date": effective_date,
                "end_date": None, "reason": note, "source_record_id": source_record_id,
                "source_url": source_url, "revision_id": revision_id,
            })
            approved_provenance.append({
                "candidate_id": candidate_id, "date_evidence_id": str(date_evidence_id),
                "revision_id": revision_id, "reviewer_note": note,
            })
        elif date_evidence_id is not None:
            raise ValueError("reject/defer decisions must not set effective_date_evidence_id")
        audit.append({
            "candidate_id": candidate_id, "decision": decision,
            "effective_date_evidence_id": date_evidence_id if decision == "approve" else None,
            "effective_date": effective_date, "reviewer_note": note,
            "reviewer": reviewer, "reviewed_at": reviewed_at.isoformat(),
        })

    normalized_events = normalize_security_events(
        event_inputs, source=str(candidates.get("source") or "cninfo"),
        collected_at=reviewed_at, max_rows=max(1, len(event_inputs)) if event_inputs else 1,
    )
    review_id = sha256(
        f"{announcement_id}|{reviewer}|{reviewed_at.isoformat()}".encode("utf-8")
    ).hexdigest()
    events_by_revision = {row["revision_id"]: row for row in normalized_events}
    event_provenance = [{
        **item, "event_id": events_by_revision[item["revision_id"]]["event_id"],
        "review_id": review_id, "document_sha256": document_sha, "document_text_sha256": document_text_sha,
        "reviewer": reviewer, "reviewed_at": reviewed_at.isoformat(),
    } for item in approved_provenance]
    return {
        "review_schema_version": "1.0.0", "review_id": review_id,
        "announcement_id": announcement_id, "security_code": security,
        "document_sha256": document_sha, "document_text_sha256": document_text_sha,
        "reviewer": reviewer,
        "reviewed_at": reviewed_at.isoformat(), "decisions": audit,
        "normalized_events": normalized_events,
        "event_provenance": event_provenance,
        "approved_event_count": len(normalized_events),
        "published": False, "ready_for_catalog_import": bool(normalized_events),
        "no_automatic_event_publish": True,
    }
