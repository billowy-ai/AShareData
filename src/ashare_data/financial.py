"""Point-in-time financial fact normalization and as-of selection."""
from __future__ import annotations
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping
from .security_master import optional_date, security_code

_STATEMENTS={"income","balance","cashflow"}
def _value(value:Any)->Decimal|None:
    if value is None or str(value).strip() in {"","--","nan","None"}: return None
    try: result=Decimal(str(value))
    except (InvalidOperation,ValueError) as exc: raise ValueError("metric_value must be numeric") from exc
    if not result.is_finite(): raise ValueError("metric_value must be finite")
    return result

def normalize_financial_facts(records:Iterable[Mapping[str,Any]],*,source:str,
    collected_at:datetime,start_period:date,end_period:date,max_rows:int=5000)->list[dict[str,Any]]:
    if start_period>end_period: raise ValueError("start_period cannot be later than end_period")
    if isinstance(max_rows,bool) or not isinstance(max_rows,int) or max_rows < 1: raise ValueError("max_rows must be a positive integer")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    rows=[]; keys=set()
    for raw in records:
        code=raw.get("security_code")
        if not isinstance(code,str) or "." not in code: raise ValueError("security_code is required")
        base,exchange=code.rsplit(".",1); code=security_code(base,exchange)
        period=optional_date(raw.get("report_period"))
        if period is None or not start_period<=period<=end_period: raise ValueError("report_period missing or outside requested range")
        statement=str(raw.get("statement_type","")).lower()
        if statement not in _STATEMENTS: raise ValueError("invalid statement_type")
        metric=str(raw.get("metric_code","")).strip()
        if not metric: raise ValueError("metric_code is required")
        announcement=optional_date(raw.get("announcement_date"))
        if announcement is None:
            raise ValueError("announcement_date is required for PIT visibility")
        available=raw.get("available_at")
        if not isinstance(available,datetime) or available.tzinfo is None or available.utcoffset() is None:
            raise ValueError("available_at must be a timezone-aware datetime")
        from zoneinfo import ZoneInfo
        market_date=available.astimezone(ZoneInfo("Asia/Shanghai")).date()
        if market_date < announcement:
            raise ValueError("available_at cannot precede announcement_date in China-local time")
        revision=str(raw.get("revision_id","")).strip()
        if not revision: raise ValueError("revision_id is required")
        key=(code,period,statement,metric,revision)
        if key in keys: raise ValueError("duplicate financial fact revision")
        keys.add(key)
        rows.append({"security_code":code,"report_period":period,"statement_type":statement,
            "metric_code":metric,"metric_value":_value(raw.get("metric_value")),
            "unit":str(raw.get("unit") or "CNY"),"currency":str(raw.get("currency") or "CNY"),
            "announcement_date":announcement,
            "available_at":available.astimezone(timezone.utc),"revision_id":revision,
            "consolidation_scope":raw.get("consolidation_scope"),"source":source,
            "source_record_id":raw.get("source_record_id"),
            "collected_at":collected_at.astimezone(timezone.utc)})
        if len(rows)>max_rows: raise ValueError(f"financial sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda r:(r["security_code"],r["report_period"],r["metric_code"],r["available_at"]))

def financial_facts_as_of(records:Iterable[Mapping[str,Any]],as_of:datetime)->list[Mapping[str,Any]]:
    """Select latest known revision for each security/period/statement/metric."""
    if as_of.tzinfo is None or as_of.utcoffset() is None: raise ValueError("as_of must be timezone aware")
    latest={}
    for row in records:
        if row["available_at"]>as_of.astimezone(timezone.utc): continue
        key=(row["security_code"],row["report_period"],row["statement_type"],row["metric_code"],row.get("consolidation_scope"))
        current=latest.get(key)
        if current is None or row["available_at"]>current["available_at"]:
            latest[key]=row
        elif row["available_at"] == current["available_at"]:
            semantic_fields = (
                "metric_value", "unit", "currency", "announcement_date",
                "statement_type", "consolidation_scope",
            )
            if any(row.get(field) != current.get(field) for field in semantic_fields):
                raise ValueError(
                    "ambiguous financial revisions share the same available_at for "
                    f"{key}; refuse arbitrary revision ordering"
                )
            # Equal-time observations with identical financial semantics may
            # differ only in provider provenance. Select provenance deterministically.
            row_identity = (
                str(row.get("revision_id") or ""),
                str(row.get("source") or ""),
                str(row.get("source_record_id") or ""),
            )
            current_identity = (
                str(current.get("revision_id") or ""),
                str(current.get("source") or ""),
                str(current.get("source_record_id") or ""),
            )
            if row_identity < current_identity:
                latest[key] = row
    return sorted(latest.values(),key=lambda r:(r["security_code"],r["report_period"],r["metric_code"]))
