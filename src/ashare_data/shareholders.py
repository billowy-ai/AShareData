"""PIT-safe normalization for shareholder plan/progress/execution events."""
from __future__ import annotations
from datetime import datetime,timezone,date
from decimal import Decimal,InvalidOperation
from typing import Any,Iterable,Mapping
from .security_master import optional_date,security_code

_STAGES={"plan","progress","completed","cancelled"}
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
    if not 1<=max_rows<=2000: raise ValueError("max_rows must be between 1 and 2000")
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
        rows.append({"event_id":event_id,"security_code":code,"shareholder_name":shareholder,
            "shareholder_role":raw.get("shareholder_role"),"event_stage":stage,"direction":direction,
            "plan_start_date":plan_start,"plan_end_date":plan_end,"announcement_date":announcement,
            "effective_date":optional_date(raw.get("effective_date")),"shares_qty":qty,
            "price_amount":price,"amount":amount,"holding_ratio_before":before,"holding_ratio_after":after,
            "source":source,"source_record_id":raw.get("source_record_id"),
            "collected_at":collected_at.astimezone(timezone.utc)})
        if len(rows)>max_rows: raise ValueError(f"shareholder sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda r:(r["announcement_date"],r["event_id"]))

def shareholder_events_as_of(records:Iterable[Mapping[str,Any]],as_of:date)->list[Mapping[str,Any]]:
    return [row for row in records if row["announcement_date"]<=as_of]
