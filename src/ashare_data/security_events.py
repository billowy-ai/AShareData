"""Security risk-event normalization with announcement/effective-time separation."""
from __future__ import annotations
from datetime import datetime, timezone, date
from hashlib import sha256
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo
from .security_master import optional_date, security_code

_EVENT_TYPES={"risk_warning_applied","risk_warning_changed","risk_warning_removed","trading_suspended","trading_resumed","delisting_risk","delisting","other"}

def normalize_security_events(records: Iterable[Mapping[str,Any]], *, source: str,
    collected_at: datetime, max_rows: int=1000) -> list[dict[str,Any]]:
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    if isinstance(max_rows,bool) or not isinstance(max_rows,int) or max_rows < 1: raise ValueError("max_rows must be a positive integer")
    rows=[]; seen=set()
    for raw in records:
        code=raw.get("security_code")
        if not isinstance(code,str) or "." not in code: raise ValueError("security_code is required")
        base,exchange=code.rsplit(".",1); code=security_code(base,exchange)
        event_type=str(raw.get("event_type","")).strip().lower()
        if event_type not in _EVENT_TYPES: raise ValueError(f"unsupported event_type: {event_type}")
        revision=str(raw.get("revision_id","")).strip()
        if not revision: raise ValueError("revision_id is required")
        announcement=optional_date(raw.get("announcement_date"))
        announced_at=raw.get("announced_at")
        if announced_at is not None and (not isinstance(announced_at,datetime) or announced_at.tzinfo is None or announced_at.utcoffset() is None):
            raise ValueError("announced_at must be a timezone-aware datetime")
        if announcement is not None and announced_at is not None:
            market_date = announced_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
            if market_date != announcement:
                raise ValueError("announcement_date conflicts with announced_at China-local date")
        effective=optional_date(raw.get("effective_date")); end=optional_date(raw.get("end_date"))
        if end is not None and effective is not None and end<=effective: raise ValueError("end_date must be later than effective_date")
        if announcement is None and announced_at is None: raise ValueError("announcement_date or announced_at is required for PIT visibility")
        record_id=raw.get("source_record_id")
        identity="|".join((code,event_type,revision,str(record_id or ""),str(effective or announcement)))
        event_id=str(raw.get("event_id") or sha256(identity.encode()).hexdigest())
        if event_id in seen: raise ValueError("duplicate security event id")
        seen.add(event_id)
        rows.append({"event_id":event_id,"security_code":code,"event_type":event_type,
            "event_subtype":raw.get("event_subtype"),"announcement_date":announcement,
            "announced_at":announced_at.astimezone(timezone.utc) if announced_at else None,
            "effective_date":effective,"end_date":end,"reason":raw.get("reason"),
            "source":source,"source_record_id":record_id,"source_url":raw.get("source_url"),
            "revision_id":revision,"collected_at":collected_at.astimezone(timezone.utc)})
        if len(rows)>max_rows: raise ValueError(f"security-event sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda r:(r["announcement_date"] or date.min,r["event_id"]))

def security_events_known_as_of(records: Iterable[Mapping[str,Any]], as_of: date) -> list[Mapping[str,Any]]:
    """Only return events announced by the China-market local date; effective dates remain separate."""
    from zoneinfo import ZoneInfo

    if type(as_of) is not date:
        raise TypeError("as_of must be datetime.date")
    market_tz = ZoneInfo("Asia/Shanghai")
    result=[]
    for row in records:
        announced_at = row.get("announced_at")
        if announced_at is not None:
            if not isinstance(announced_at, datetime) or announced_at.tzinfo is None or announced_at.utcoffset() is None:
                raise ValueError("announced_at must be a timezone-aware datetime")
            known_date = announced_at.astimezone(market_tz).date()
        else:
            known_date = row.get("announcement_date")
        if known_date is not None and known_date <= as_of:
            result.append(row)
    return result

def risk_warning_state_as_of(records: Iterable[Mapping[str,Any]], security: str, as_of: date) -> str|None:
    events=[r for r in security_events_known_as_of(records,as_of)
        if r["security_code"]==security and r["event_type"] in {"risk_warning_applied","risk_warning_changed","risk_warning_removed"}
        and r.get("effective_date") is not None and r["effective_date"]<=as_of
        and (r.get("end_date") is None or as_of < r["end_date"])]
    if not events: return None
    latest_effective=max(r["effective_date"] for r in events)
    latest_rows=[r for r in events if r["effective_date"]==latest_effective]
    latest_states={(r["event_type"],r.get("event_subtype"),r.get("end_date")) for r in latest_rows}
    if len(latest_states)>1:
        raise ValueError(f"ambiguous risk-warning events for {security} at effective date {latest_effective}")
    latest=latest_rows[0]
    if latest["event_type"]=="risk_warning_removed": return "none"
    return latest.get("event_subtype") or ("active" if latest["event_type"]=="risk_warning_applied" else "changed")
