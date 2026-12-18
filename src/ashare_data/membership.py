"""Point-in-time index and industry membership normalization."""
from __future__ import annotations
from datetime import date
from typing import Any, Iterable, Mapping
from .security_master import optional_date, security_code

def _interval(raw:Mapping[str,Any])->tuple[date,date|None]:
    start=optional_date(raw.get("valid_from")); end=optional_date(raw.get("valid_to"))
    if start is None: raise ValueError("valid_from is required")
    if end is not None and end<=start: raise ValueError("valid_to must be later than valid_from")
    return start,end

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
        index_code=str(raw.get("index_code","")).strip()
        member=raw.get("member_code")
        if not index_code: raise ValueError("index_code is required")
        if not isinstance(member,str) or "." not in member: raise ValueError("member_code must be canonical security code")
        base,exchange=member.rsplit(".",1); member=security_code(base,exchange)
        start,end=_interval(raw); key=(index_code,member,start)
        if key in seen: raise ValueError("duplicate index constituent interval")
        seen.add(key)
        rows.append({"index_code":index_code,"member_code":member,"valid_from":start,"valid_to":end,
            "announcement_date":optional_date(raw.get("announcement_date")),"source":source,
            "source_record_id":raw.get("source_record_id")})
        if len(rows)>max_rows: raise ValueError(f"index membership sample exceeds max_rows={max_rows}")
    _check_intervals(rows,("index_code","member_code"))
    return sorted(rows,key=lambda r:(r["index_code"],r["member_code"],r["valid_from"]))

def normalize_industry_members(records:Iterable[Mapping[str,Any]],*,source:str,max_rows:int=5000)->list[dict[str,Any]]:
    rows=[]; seen=set()
    for raw in records:
        system=str(raw.get("classification_system","")).strip()
        industry=str(raw.get("industry_code","")).strip()
        member=raw.get("member_code")
        if not system or not industry: raise ValueError("classification_system and industry_code are required")
        if not isinstance(member,str) or "." not in member: raise ValueError("member_code must be canonical security code")
        base,exchange=member.rsplit(".",1); member=security_code(base,exchange)
        start,end=_interval(raw); key=(system,member,start)
        if key in seen: raise ValueError("duplicate industry membership interval")
        seen.add(key)
        rows.append({"classification_system":system,"classification_version":raw.get("classification_version"),
            "industry_code":industry,"member_code":member,"valid_from":start,"valid_to":end,
            "announcement_date":optional_date(raw.get("announcement_date")),"source":source,
            "source_record_id":raw.get("source_record_id")})
        if len(rows)>max_rows: raise ValueError(f"industry membership sample exceeds max_rows={max_rows}")
    _check_intervals(rows,("classification_system","member_code"))
    return sorted(rows,key=lambda r:(r["classification_system"],r["member_code"],r["valid_from"]))

def members_as_of(records:Iterable[Mapping[str,Any]],*,as_of:date,group_field:str,group_value:str)->list[str]:
    members=set()
    for row in records:
        if row.get(group_field)==group_value and row["valid_from"]<=as_of and (row.get("valid_to") is None or as_of<row["valid_to"]):
            members.add(row["member_code"])
    return sorted(members)
