"""Rule-based CNINFO event/date candidates; never publishes normalized business events."""
from __future__ import annotations

import re
from datetime import date
from hashlib import sha256
from typing import Any, Mapping

from ..security_master import security_code

MAX_ANNOUNCEMENT_TEXT_CHARS = 2_000_000
_DATE_PATTERN = re.compile(
    r"(?P<year>20\d{2})\s*年\s*(?P<month>0?[1-9]|1[0-2])\s*月\s*"
    r"(?P<day>0?[1-9]|[12]\d|3[01])\s*日"
)
_EVENT_RULES = (
    ("RISK_REMOVE_DELIST", "risk_warning_removed", "delisting_risk",
     re.compile(r"撤销[^，。；\n]{0,16}退市风险警示")),
    ("RISK_REMOVE_OTHER", "risk_warning_removed", "other_risk",
     re.compile(r"撤销[^，。；\n]{0,16}其他风险警示")),
    ("RISK_APPLY_DELIST", "risk_warning_applied", "delisting_risk",
     re.compile(r"(?:被)?实施[^，。；\n]{0,16}退市风险警示")),
    ("RISK_APPLY_OTHER", "risk_warning_applied", "other_risk",
     re.compile(r"(?:被)?实施[^，。；\n]{0,16}其他风险警示")),
    ("RISK_CHANGE", "risk_warning_changed", "risk_warning_type_change",
     re.compile(r"风险警示[^，。；\n]{0,16}(?:变更|调整)")),
    ("DELISTING_PERIOD", "delisting_risk", "delisting_arrangement_period",
     re.compile(r"(?:进入|开始进入|进入到)?退市整理期")),
    ("DELISTING", "delisting", "termination",
     re.compile(r"(?:股票)?(?:终止上市|摘牌)")),
    ("TRADING_SUSPENDED", "trading_suspended", None,
     re.compile(r"(?:停牌|停复牌)")),
    ("TRADING_RESUMED", "trading_resumed", None,
     re.compile(r"(?:复牌|停复牌)")),
)


def _claim_status(title: str, start: int, end: int) -> str:
    context = title[max(0, start - 20):min(len(title), end + 40)]
    return "conditional" if any(
        word in context for word in ("可能", "拟", "预计", "事先告知书", "预先告知")
    ) else "asserted"


def _date_roles(context: str) -> list[str]:
    roles = []
    if "公告日期" in context or "披露日期" in context:
        roles.append("announcement_date_candidate")
    if any(word in context for word in ("实施风险警示", "撤销风险警示", "风险警示")):
        roles.append("risk_warning_effective_date_candidate")
    if "停牌" in context:
        roles.append("trading_suspension_date_candidate")
    if "复牌" in context:
        roles.append("trading_resumption_date_candidate")
    if any(word in context for word in ("终止上市", "摘牌")):
        roles.append("delisting_date_candidate")
    if "退市整理期" in context:
        roles.append("delisting_arrangement_date_candidate")
    return roles or ["unclassified_date_candidate"]


def extract_cninfo_event_candidates(
    announcement: Mapping[str, Any],
    text: str,
    *,
    context_chars: int = 60,
) -> dict[str, Any]:
    """Extract title-based event candidates and explicit date evidence for human review."""
    if not isinstance(announcement, Mapping):
        raise TypeError("announcement must be a mapping")
    announcement_id = str(announcement.get("announcement_id", "")).strip()
    security = str(announcement.get("security_code", "")).strip().upper()
    title = str(announcement.get("announcement_title", "")).strip()
    if not announcement_id or not security or "." not in security or not title:
        raise ValueError("announcement_id, security_code and announcement_title are required")
    base, exchange = security.rsplit(".", 1)
    canonical = security_code(base, exchange)
    if not isinstance(text, str):
        raise TypeError("announcement text must be a string")
    if len(text) > MAX_ANNOUNCEMENT_TEXT_CHARS:
        raise ValueError(f"announcement text exceeds {MAX_ANNOUNCEMENT_TEXT_CHARS} characters")
    if isinstance(context_chars, bool) or not isinstance(context_chars, int) or not 10 <= context_chars <= 200:
        raise ValueError("context_chars must be between 10 and 200")

    candidate_events, seen_events = [], set()
    for rule_id, event_type, subtype, pattern in _EVENT_RULES:
        for match in pattern.finditer(title):
            identity = f"{announcement_id}|{rule_id}|{match.start()}|{match.group(0)}"
            candidate_id = sha256(identity.encode("utf-8")).hexdigest()
            if candidate_id in seen_events:
                continue
            seen_events.add(candidate_id)
            candidate_events.append({
                "candidate_id": candidate_id, "event_type_candidate": event_type,
                "event_subtype_candidate": subtype, "rule_id": rule_id,
                "matched_title_text": match.group(0), "title_span": [match.start(), match.end()],
                "claim_status": _claim_status(title, match.start(), match.end()),
                "requires_manual_review": True,
            })

    date_evidence, seen_dates = [], set()
    for match in _DATE_PATTERN.finditer(text):
        try:
            parsed = date(int(match.group("year")), int(match.group("month")), int(match.group("day")))
        except ValueError:
            continue
        start = max(0, match.start() - context_chars)
        end = min(len(text), match.end() + context_chars)
        context = text[start:end]
        roles = _date_roles(context)
        identity = (parsed.isoformat(), match.start(), tuple(roles))
        if identity in seen_dates:
            continue
        seen_dates.add(identity)
        date_evidence_id = sha256(
            f"{announcement_id}|date|{parsed.isoformat()}|{match.start()}|{roles}".encode("utf-8")
        ).hexdigest()
        date_evidence.append({
            "date_evidence_id": date_evidence_id,
            "date_candidate": parsed.isoformat(), "matched_text": match.group(0),
            "text_span": [match.start(), match.end()], "context": context,
            "date_roles": roles, "requires_manual_review": True,
        })

    return {
        "announcement_id": announcement_id, "security_code": canonical,
        "announcement_title": title,
        "announcement_date": announcement.get("announcement_date"),
        "announced_at": announcement.get("announced_at"),
        "query_category": announcement.get("query_category"),
        "source": announcement.get("source", "cninfo"),
        "source_record_id": announcement.get("source_record_id"),
        "source_url": announcement.get("source_url"),
        "document_sha256": announcement.get("document_sha256"),
        "document_text_sha256": announcement.get("document_text_sha256"),
        "document_text_status": announcement.get("document_text_status"),
        "document_text_truncated": announcement.get("document_text_truncated"),
        "candidate_events": candidate_events,
        "date_evidence": date_evidence,
        "classification_status": "candidate_only" if candidate_events or date_evidence else "unclassified",
        "requires_manual_review": True,
        "no_automatic_event_publish": True,
    }
