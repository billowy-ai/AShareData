"""Industry membership normalization and conservative interval reconciliation.

Snapshot differences are observations, not proof of business-effective dates.
Only source-supplied effective dates may populate valid_from / valid_to.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from .protocol import BaseCollector
from ..security_master import security_code as normalize_security_code


_REQUIRED = ("classification_system", "classification_version", "industry_code",
             "member_code", "snapshot_date", "source")


def _day(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        raise TypeError(f"{field} must be a date, not datetime")
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc


def _member_code(value: Any) -> str:
    raw = str(value or "").strip().upper()
    if "." in raw:
        code, exchange = raw.split(".", 1)
    else:
        code = raw
        if code.startswith("6"):
            exchange = "SH"
        elif code.startswith(("0", "3")):
            exchange = "SZ"
        elif code.startswith(("4", "8")):
            exchange = "BJ"
        else:
            raise ValueError(f"cannot infer exchange for industry member code: {value!r}")
    return normalize_security_code(code, exchange)


def normalize_industry_member_snapshot(
    records: Iterable[Mapping[str, Any]], *, classification_system: str,
    classification_version: str, snapshot_date: date, source: str,
    collected_at: datetime | None = None, available_at: datetime | None = None,
    max_rows: int = 100_000,
) -> list[dict[str, Any]]:
    """Normalize one complete provider snapshot; never infer effective dates."""
    if any(not isinstance(v, str) or not v.strip() for v in
           (classification_system, classification_version, source)):
        raise ValueError("classification system, version and source are required")
    if type(snapshot_date) is not date:
        raise TypeError("snapshot_date must be datetime.date")
    if max_rows < 1:
        raise ValueError("max_rows must be positive")
    collected = collected_at or datetime.now(timezone.utc)
    available = available_at or collected
    if collected.tzinfo is None or available.tzinfo is None:
        raise ValueError("collected_at and available_at must be timezone-aware")
    output, seen = [], set()
    for raw in records:
        if not isinstance(raw, Mapping):
            raise TypeError("industry membership rows must be mappings")
        industry = str(raw.get("industry_code") or "").strip()
        member = _member_code(raw.get("member_code"))
        if not industry or not member:
            raise ValueError("industry_code and member_code are required")
        key = (industry, member)
        if key in seen:
            raise ValueError(f"duplicate industry membership: {key}")
        seen.add(key)
        output.append({
            "classification_system": classification_system,
            "classification_version": classification_version,
            "industry_code": industry,
            "member_code": member,
            "snapshot_date": snapshot_date,
            "source": source,
            "source_record_id": (str(raw["source_record_id"])
                                 if raw.get("source_record_id") is not None else None),
            "source_update_date": (_day(raw["source_update_date"], "source_update_date")
                                   if raw.get("source_update_date") else None),
            "available_at": available,
            "collected_at": collected,
        })
        if len(output) > max_rows:
            raise ValueError(f"industry membership snapshot exceeds max_rows={max_rows}")
    if not output:
        raise ValueError("industry membership snapshot is empty")
    return sorted(output, key=lambda r: (r["industry_code"], r["member_code"]))


def reconcile_membership_snapshots(
    snapshots: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Derive observed-presence intervals from complete dated snapshots.

    observed_to is the first later complete snapshot date where the member is
    absent. This is an observation boundary, never a business-effective date.
    """
    taxonomies: dict[tuple, dict[date, set[str]]] = defaultdict(lambda: defaultdict(set))
    metadata: dict[tuple, list[Mapping[str, Any]]] = defaultdict(list)
    for row in snapshots:
        required = ("classification_system", "classification_version",
                    "industry_code", "member_code", "snapshot_date", "source")
        missing = [name for name in required if row.get(name) is None]
        if missing:
            raise ValueError(f"snapshot row missing fields: {missing}")
        taxonomy = (row["classification_system"], row["classification_version"],
                    row["industry_code"], row["source"])
        day = _day(row["snapshot_date"], "snapshot_date")
        member = _member_code(row["member_code"])
        if not member:
            raise ValueError("member_code cannot be empty")
        if member in taxonomies[taxonomy][day]:
            raise ValueError(f"duplicate member in snapshot: {taxonomy}/{day}/{member}")
        taxonomies[taxonomy][day].add(member)
        metadata[taxonomy].append(row)

    output = []
    for taxonomy, dated_members in taxonomies.items():
        all_dates = sorted(dated_members)
        all_members = sorted(set().union(*dated_members.values()))
        rows_for_taxonomy = metadata[taxonomy]
        for member in all_members:
            active_from = None
            for day in all_dates:
                present = member in dated_members[day]
                if present and active_from is None:
                    active_from = day
                elif not present and active_from is not None:
                    prior_days = [d for d in all_dates if active_from <= d < day]
                    relevant = [r for r in rows_for_taxonomy
                                if r["member_code"] == member
                                and _day(r["snapshot_date"], "snapshot_date") in prior_days
                                and r.get("available_at") is not None]
                    output.append({
                        "classification_system": taxonomy[0],
                        "classification_version": taxonomy[1],
                        "industry_code": taxonomy[2], "member_code": member,
                        "source": taxonomy[3], "observed_from": active_from,
                        "observed_to": day, "temporal_precision": "snapshot_only",
                        "available_at": max((r["available_at"] for r in relevant), default=None),
                        "collected_at": max((r["collected_at"] for r in relevant
                                             if r.get("collected_at") is not None), default=None),
                        "source_record_ids_json": None,
                    })
                    active_from = None
            if active_from is not None:
                relevant = [r for r in rows_for_taxonomy
                            if member == r["member_code"]
                            and _day(r["snapshot_date"], "snapshot_date") >= active_from]
                output.append({
                    "classification_system": taxonomy[0],
                    "classification_version": taxonomy[1],
                    "industry_code": taxonomy[2], "member_code": member,
                    "source": taxonomy[3], "observed_from": active_from,
                    "observed_to": None, "temporal_precision": "snapshot_only",
                    "available_at": max((r["available_at"] for r in relevant
                                         if r.get("available_at") is not None), default=None),
                    "collected_at": max((r["collected_at"] for r in relevant
                                         if r.get("collected_at") is not None), default=None),
                    "source_record_ids_json": None,
                })
    return sorted(output, key=lambda r: (r["classification_system"],
        r["classification_version"], r["industry_code"], r["member_code"],
        r["source"], r["observed_from"]))


def normalize_effective_membership(
    records: Iterable[Mapping[str, Any]], *, classification_system: str,
    classification_version: str, source: str,
) -> list[dict[str, Any]]:
    """Normalize records whose provider explicitly supplies business validity."""
    output, seen = [], set()
    for raw in records:
        member = str(raw.get("member_code") or "").strip()
        industry = str(raw.get("industry_code") or "").strip()
        start = _day(raw.get("valid_from"), "valid_from")
        end = _day(raw["valid_to"], "valid_to") if raw.get("valid_to") else None
        if not member or not industry:
            raise ValueError("industry_code and member_code are required")
        if end is not None and end <= start:
            raise ValueError("valid_to must be later than valid_from (half-open interval)")
        key = (industry, member, start)
        if key in seen:
            raise ValueError(f"duplicate effective membership: {key}")
        seen.add(key)
        available = raw.get("available_at")
        collected = raw.get("collected_at")
        if available is None or collected is None:
            raise ValueError("effective membership requires available_at and collected_at evidence")
        if available.tzinfo is None or collected.tzinfo is None:
            raise ValueError("available_at and collected_at must be timezone-aware")
        output.append({
            "classification_system": classification_system,
            "classification_version": classification_version,
            "industry_code": industry, "member_code": member,
            "valid_from": start, "valid_to": end,
            "temporal_precision": "effective_interval",
            "source": source, "available_at": available,
            "collected_at": collected,
            "source_record_ids_json": raw.get("source_record_ids_json"),
        })
    return output


def query_industry_members_as_of(
    rows: Iterable[Mapping[str, Any]], *, classification_system: str,
    classification_version: str, industry_code: str, as_of_date: date,
    knowledge_cutoff: datetime | None = None,
) -> list[dict[str, Any]]:
    """PIT query: effective intervals only; snapshot-only evidence is excluded."""
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be datetime.date")
    if knowledge_cutoff is not None and knowledge_cutoff.tzinfo is None:
        raise ValueError("knowledge_cutoff must be timezone-aware")
    selected = []
    for row in rows:
        if (row.get("classification_system") != classification_system
                or row.get("classification_version") != classification_version
                or row.get("industry_code") != industry_code
                or row.get("temporal_precision") != "effective_interval"):
            continue
        start, end = row.get("valid_from"), row.get("valid_to")
        if start is None or start > as_of_date or (end is not None and end <= as_of_date):
            continue
        available = row.get("available_at")
        if knowledge_cutoff is not None and (available is None or available > knowledge_cutoff):
            continue
        selected.append(dict(row))
    selected.sort(key=lambda r: r["member_code"])
    members = [row["member_code"] for row in selected]
    if len(members) != len(set(members)):
        raise ValueError("overlapping effective membership intervals; PIT result is ambiguous")
    return selected


class IndustryMemberSnapshotCollector(BaseCollector):
    """Collect one bounded current-membership snapshot per requested industry."""

    dataset_name = "industry_member_snapshots"

    def __init__(self, source_id: str, fetch_one: Callable[[str], Iterable[Mapping[str, Any]]],
                 *, member_code_column: str, industry_name_by_code: Mapping[str, str] | None = None):
        if source_id not in {"akshare", "tqcenter", "baostock"}:
            raise ValueError("unsupported industry membership source")
        if not callable(fetch_one) or not member_code_column:
            raise ValueError("fetch_one and member_code_column are required")
        self.source_id = source_id
        self.fetch_one = fetch_one
        self.member_code_column = member_code_column
        self.industry_name_by_code = dict(industry_name_by_code or {})

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match industry-member collector")
        codes = request.parameters.get("industry_codes")
        if not isinstance(codes, (list, tuple)) or not codes or len(set(codes)) != len(codes):
            raise ValueError("industry member collection requires unique industry_codes")
        snapshot_date = request.parameters.get("snapshot_date")
        if type(snapshot_date) is not date:
            raise TypeError("snapshot_date must be datetime.date")
        max_rows = request.parameters.get("max_rows", 100_000)
        count = 0
        for raw_industry_code in codes:
            industry_code = str(raw_industry_code).strip()
            if not industry_code:
                raise ValueError("industry_code cannot be empty")
            rows = self.fetch_one(industry_code)
            if not rows:
                raise ValueError(f"{self.source_id} returned no members for {industry_code}")
            seen = set()
            for raw in rows:
                if not isinstance(raw, Mapping):
                    raise TypeError("provider membership rows must be mappings")
                member_code = str(raw.get(self.member_code_column) or "").strip()
                if not member_code:
                    raise ValueError(f"missing member code for industry {industry_code}")
                if member_code in seen:
                    raise ValueError(f"duplicate member {member_code} in {industry_code}")
                seen.add(member_code)
                count += 1
                if count > max_rows:
                    raise ValueError(f"industry membership sample exceeds max_rows={max_rows}")
                yield {
                    "industry_code": industry_code,
                    "member_code": member_code,
                    "source_record_id": raw.get("source_record_id"),
                    "source_update_date": raw.get("source_update_date"),
                }


def fetch_akshare_industry_members(industry_name: str):
    """Fetch a current Eastmoney industry constituent list; no historical date support."""
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for industry member collection") from exc
    fetcher = getattr(ak, "stock_board_industry_cons_em", None)
    if not callable(fetcher):
        raise RuntimeError("AKShare stock_board_industry_cons_em is unavailable")
    frame = fetcher(symbol=industry_name)
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no current members for {industry_name}")
    return frame.to_dict(orient="records")


def akshare_industry_member_collector(
    industry_name_by_code: Mapping[str, str],
) -> IndustryMemberSnapshotCollector:
    def fetch_one(code: str):
        try:
            name = industry_name_by_code[code]
        except KeyError as exc:
            raise ValueError(f"industry name is not registered for {code}") from exc
        return fetch_akshare_industry_members(name)
    return IndustryMemberSnapshotCollector(
        "akshare", fetch_one, member_code_column="代码",
        industry_name_by_code=industry_name_by_code,
    )


def tqcenter_industry_member_collector(
    fetch_one: Callable[[str], Iterable[Mapping[str, Any]]], *,
    member_code_column: str,
) -> IndustryMemberSnapshotCollector:
    return IndustryMemberSnapshotCollector(
        "tqcenter", fetch_one, member_code_column=member_code_column,
    )
