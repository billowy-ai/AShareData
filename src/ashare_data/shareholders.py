"""PIT-safe normalization for shareholder plan/progress/execution events."""
from __future__ import annotations
from datetime import datetime,timezone,date,time
from zoneinfo import ZoneInfo
import hashlib,json
from decimal import Decimal,InvalidOperation
from typing import Any,Iterable,Mapping
from collections import defaultdict
from .security_master import optional_date,security_code

_STAGES={"plan","progress","completed","cancelled","not_implemented"}
_DIRECTIONS={"increase","decrease","unknown"}
def _decimal(value:Any,field:str)->Decimal|None:
    if value is None or str(value).strip() in {"","--","nan","None"}: return None
    try: result=Decimal(str(value))
    except (InvalidOperation,ValueError) as exc: raise ValueError(f"{field} must be numeric") from exc
    if not result.is_finite(): raise ValueError(f"{field} must be finite")
    return result

def normalize_shareholder_events(records:Iterable[Mapping[str,Any]],*,source:str,
    collected_at:datetime,max_rows:int=2000)->list[dict[str,Any]]:
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    if isinstance(max_rows,bool) or not isinstance(max_rows,int) or max_rows<1: raise ValueError("max_rows must be a positive integer")
    rows=[]; seen=set()
    for raw in records:
        code=raw.get("security_code")
        if not isinstance(code,str) or "." not in code: raise ValueError("security_code is required")
        base,exchange=code.rsplit(".",1); code=security_code(base,exchange)
        shareholder=str(raw.get("shareholder_name","")).strip()
        if not shareholder: raise ValueError("shareholder_name is required")
        stage=str(raw.get("event_stage","")).lower(); direction=str(raw.get("direction","unknown")).lower()
        if stage not in _STAGES: raise ValueError("invalid event_stage")
        if direction not in _DIRECTIONS: raise ValueError("invalid direction")
        announcement=optional_date(raw.get("announcement_date"))
        if announcement is None: raise ValueError("announcement_date is required for PIT visibility")
        plan_start=optional_date(raw.get("plan_start_date")); plan_end=optional_date(raw.get("plan_end_date"))
        if plan_start and plan_end and plan_end<plan_start: raise ValueError("plan_end_date cannot precede plan_start_date")
        event_id=str(raw.get("event_id","")).strip()
        if not event_id: raise ValueError("event_id is required")
        if event_id in seen: raise ValueError("duplicate shareholder event id")
        seen.add(event_id)
        qty=_decimal(raw.get("shares_qty"),"shares_qty"); price=_decimal(raw.get("price_amount"),"price_amount")
        amount=_decimal(raw.get("amount"),"amount"); before=_decimal(raw.get("holding_ratio_before"),"holding_ratio_before")
        after=_decimal(raw.get("holding_ratio_after"),"holding_ratio_after")
        if any(x is not None and x<0 for x in (qty,price,amount)): raise ValueError("shares, price and amount cannot be negative")
        if any(x is not None and not Decimal("0")<=x<=Decimal("1") for x in (before,after)): raise ValueError("holding ratios must be between 0 and 1")
        available_at=raw.get("available_at")
        if available_at is None:
            available_at=datetime.combine(
                announcement,time(23,59,59),tzinfo=ZoneInfo("Asia/Shanghai")
            )
        if not isinstance(available_at,datetime) or available_at.tzinfo is None or available_at.utcoffset() is None:
            raise ValueError("available_at must be timezone-aware")
        available_market_date=available_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
        if available_market_date < announcement:
            raise ValueError("available_at cannot precede announcement_date in China-local time")
        if available_at.astimezone(timezone.utc)>collected_at.astimezone(timezone.utc):
            raise ValueError("available_at cannot be later than collected_at")
        revision=str(raw.get("revision_id","")).strip()
        if not revision:
            encoded=json.dumps(dict(raw),sort_keys=True,ensure_ascii=False,default=str,separators=(",",":"))
            revision=hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        rows.append({"event_id":event_id,"security_code":code,"shareholder_name":shareholder,
            "shareholder_role":raw.get("shareholder_role"),"event_stage":stage,"direction":direction,
            "plan_start_date":plan_start,"plan_end_date":plan_end,"announcement_date":announcement,
            "effective_date":optional_date(raw.get("effective_date")),"shares_qty":qty,
            "price_amount":price,"amount":amount,"holding_ratio_before":before,"holding_ratio_after":after,
            "source":source,"source_record_id":raw.get("source_record_id"),
            "parent_event_id": (
                str(raw.get("parent_event_id")).strip()
                if raw.get("parent_event_id") is not None and str(raw.get("parent_event_id")).strip()
                else None
            ),
            "available_at":available_at.astimezone(timezone.utc),"revision_id":revision,
            "collected_at":collected_at.astimezone(timezone.utc)})
        if len(rows)>max_rows: raise ValueError(f"shareholder sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda r:(r["announcement_date"],r["event_id"]))

def shareholder_events_as_of(records:Iterable[Mapping[str,Any]],as_of:date|datetime)->list[Mapping[str,Any]]:
    if isinstance(as_of,datetime):
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("as_of datetime must be timezone-aware")
        cutoff=as_of.astimezone(timezone.utc)
        return [row for row in records if row["available_at"]<=cutoff]
    if type(as_of) is not date:
        raise TypeError("as_of must be date or timezone-aware datetime")
    market_tz=ZoneInfo("Asia/Shanghai")
    return [row for row in records if row["available_at"].astimezone(market_tz).date()<=as_of]



def shareholder_event_lifecycle_as_of(
    records: Iterable[Mapping[str, Any]], as_of: date | datetime,
) -> list[dict[str, Any]]:
    """Reconstruct explicitly linked shareholder plan/progress/execution state as of a PIT cutoff.

    Records without parent_event_id remain independent events. The function
    never guesses that two announcements concern the same underlying plan.
    """
    visible = list(shareholder_events_as_of(records, as_of))
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in visible:
        lifecycle_id = str(row.get("parent_event_id") or row["event_id"]).strip()
        if not lifecycle_id:
            raise ValueError("shareholder lifecycle identity cannot be empty")
        grouped[lifecycle_id].append(row)

    output = []
    for lifecycle_id, events in sorted(grouped.items()):
        identities = {
            (row["security_code"], row["shareholder_name"])
            for row in events
        }
        directions = {
            row["direction"] for row in events
            if row["direction"] not in {None, "", "unknown"}
        }
        if len(identities) != 1 or len(directions) > 1:
            raise ValueError(
                f"shareholder lifecycle {lifecycle_id} mixes security/shareholder/direction identities"
            )
        events.sort(key=lambda row: (
            row["available_at"], row["announcement_date"], row["event_id"],
        ))
        latest_at = max(row["available_at"] for row in events)
        latest_rows = [row for row in events if row["available_at"] == latest_at]
        latest_states = {
            (row["event_stage"], row.get("shares_qty"), row.get("amount"),
             row.get("effective_date"))
            for row in latest_rows
        }
        if len(latest_states) != 1:
            raise ValueError(
                f"ambiguous shareholder lifecycle state at {latest_at}: {lifecycle_id}"
            )
        latest = min(latest_rows, key=lambda row: (
            str(row.get("revision_id") or ""), str(row["event_id"]),
        ))
        output.append({
            "lifecycle_id": lifecycle_id,
            "security_code": latest["security_code"],
            "shareholder_name": latest["shareholder_name"],
            "direction": next(iter(directions)) if directions else latest["direction"],
            "current_stage": latest["event_stage"],
            "latest_event_id": latest["event_id"],
            "available_at": latest["available_at"],
            "event_ids": [row["event_id"] for row in events],
            "events": events,
        })
    return output
