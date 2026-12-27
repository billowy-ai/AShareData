"""Point-in-time index and industry membership normalization."""
from __future__ import annotations
from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo
from .security_master import optional_date, security_code

def _interval(raw: Mapping[str, Any]) -> tuple[date, date | None]:
    start=optional_date(raw.get("valid_from")); end=optional_date(raw.get("valid_to"))
    if start is None: raise ValueError("valid_from is required")
    if end is not None and end<=start: raise ValueError("valid_to must be later than valid_from")
    return start,end

def _pit_availability(raw: Mapping[str, Any], announcement_date: date | None):
    available=raw.get("available_at")
    if available is not None:
        if not isinstance(available,datetime) or available.tzinfo is None or available.utcoffset() is None:
            raise ValueError("available_at must be a timezone-aware datetime")
        if announcement_date is not None and available.astimezone(ZoneInfo("Asia/Shanghai")).date()<announcement_date:
            raise ValueError("available_at cannot precede announcement_date in China-local time")
    elif announcement_date is not None:
        available=datetime.combine(announcement_date,time(23,59,59),tzinfo=ZoneInfo("Asia/Shanghai"))
    return available.astimezone(timezone.utc) if available is not None else None

def _check_intervals(rows:list[dict[str,Any]],group_fields:tuple[str,...])->None:
    groups={}
    for row in rows: groups.setdefault(tuple(row[f] for f in group_fields),[]).append(row)
    for key,items in groups.items():
        items.sort(key=lambda r:r["valid_from"])
        for left,right in zip(items,items[1:]):
            if left["valid_to"] is None or right["valid_from"]<left["valid_to"]:
                raise ValueError(f"overlapping membership intervals: {key}")

def normalize_index_constituents(records:Iterable[Mapping[str,Any]],*,source:str,max_rows:int=5000)->list[dict[str,Any]]:
    rows=[]; seen=set()
    for raw in records:
        index_code=str(raw.get("index_code","")).strip(); member=raw.get("member_code")
        if not index_code: raise ValueError("index_code is required")
        if not isinstance(member,str) or "." not in member: raise ValueError("member_code must be canonical security code")
        base,exchange=member.rsplit(".",1); member=security_code(base,exchange)
        start,end=_interval(raw); key=(index_code,member,start)
        if key in seen: raise ValueError("duplicate index constituent interval")
        seen.add(key); announcement_date=optional_date(raw.get("announcement_date"))
        available_at=_pit_availability(raw,announcement_date)
        rows.append({"index_code":index_code,"member_code":member,"valid_from":start,"valid_to":end,
            "announcement_date":announcement_date,"available_at":available_at,"pit_usable":available_at is not None,
            "source":source,"source_record_id":raw.get("source_record_id")})
        if len(rows)>max_rows: raise ValueError(f"index membership sample exceeds max_rows={max_rows}")
    _check_intervals(rows,("index_code","member_code"))
    return sorted(rows,key=lambda r:(r["index_code"],r["member_code"],r["valid_from"]))

def normalize_industry_members(records:Iterable[Mapping[str,Any]],*,source:str,max_rows:int=5000)->list[dict[str,Any]]:
    """Normalize source-effective intervals; keep taxonomy versions PIT-distinct."""
    rows=[]; seen=set()
    for raw in records:
        # Validate the source-effective interval before taxonomy metadata so malformed
        # dates are reported consistently, even when classification fields are absent.
        start,end=_interval(raw)
        system=str(raw.get("classification_system","")).strip()
        version=str(raw.get("classification_version","")).strip()
        industry=str(raw.get("industry_code","")).strip(); member=raw.get("member_code")
        if not system or not version or not industry:
            raise ValueError("classification_system, classification_version and industry_code are required")
        if not isinstance(member,str) or "." not in member: raise ValueError("member_code must be canonical security code")
        base,exchange=member.rsplit(".",1); member=security_code(base,exchange)
        key=(system,version,industry,member,start)
        if key in seen: raise ValueError("duplicate industry membership interval")
        seen.add(key); announcement_date=optional_date(raw.get("announcement_date"))
        available_at=_pit_availability(raw,announcement_date)
        rows.append({"classification_system":system,"classification_version":version,
            "industry_code":industry,"member_code":member,"valid_from":start,"valid_to":end,
            "announcement_date":announcement_date,"available_at":available_at,
            "pit_usable":available_at is not None,"source":source,"source_record_id":raw.get("source_record_id")})
        if len(rows)>max_rows: raise ValueError(f"industry membership sample exceeds max_rows={max_rows}")
    _check_intervals(rows,("classification_system","classification_version","member_code"))
    return sorted(rows,key=lambda r:(r["classification_system"],r["classification_version"],r["industry_code"],r["member_code"],r["valid_from"]))

def members_as_of(records:Iterable[Mapping[str,Any]],*,as_of:date,group_field:str,group_value:str)->list[str]:
    """Return effective-date membership only; this is not a PIT knowledge query."""
    if type(as_of) is not date: raise TypeError("as_of must be datetime.date")
    return sorted({row["member_code"] for row in records if row.get(group_field)==group_value
        and row["valid_from"]<=as_of and (row.get("valid_to") is None or as_of<row["valid_to"])})

def members_known_as_of(records:Iterable[Mapping[str,Any]],*,as_of:date,knowledge_cutoff:datetime,
    group_field:str,group_value:str)->list[str]:
    """Return only members both effective and demonstrably known by the PIT cutoff."""
    if type(as_of) is not date: raise TypeError("as_of must be datetime.date")
    if not isinstance(knowledge_cutoff,datetime) or knowledge_cutoff.tzinfo is None or knowledge_cutoff.utcoffset() is None:
        raise ValueError("knowledge_cutoff must be a timezone-aware datetime")
    cutoff=knowledge_cutoff.astimezone(timezone.utc); members=set()
    for row in records:
        if row.get(group_field)!=group_value or row.get("pit_usable") is False: continue
        available=row.get("available_at")
        if available is None: continue
        if not isinstance(available,datetime) or available.tzinfo is None or available.utcoffset() is None:
            raise ValueError("membership available_at must be a timezone-aware datetime")
        announcement=row.get("announcement_date")
        if announcement is not None and available.astimezone(ZoneInfo("Asia/Shanghai")).date()<announcement:
            raise ValueError("membership available_at cannot precede announcement_date in China-local time")
        if available.astimezone(timezone.utc)>cutoff: continue
        if row["valid_from"]<=as_of and (row.get("valid_to") is None or as_of<row["valid_to"]):
            members.add(row["member_code"])
    return sorted(members)
