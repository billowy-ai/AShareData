"""Concept-board master and membership data with conservative PIT semantics.

Concept taxonomies are independent from industry classification systems.
Snapshot changes are observations, never inferred business-effective dates.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from .protocol import BaseCollector
from ..security_master import security_code


def _day(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        raise TypeError(f"{field} must be a date, not datetime")
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc


def _code(value: Any) -> str:
    raw = str(value or "").strip().upper()
    if "." in raw:
        base, exchange = raw.rsplit(".", 1)
    else:
        base = raw
        if base.startswith("6"):
            exchange = "SH"
        elif base.startswith(("0", "3")):
            exchange = "SZ"
        elif base.startswith(("4", "8")):
            exchange = "BJ"
        else:
            raise ValueError(f"cannot infer exchange for concept member: {value!r}")
    return security_code(base, exchange)


def normalize_concept_master(
    records: Iterable[Mapping[str, Any]], *, taxonomy: str,
    taxonomy_version: str, source: str, collected_at: datetime | None = None,
    max_rows: int = 20_000,
) -> list[dict[str, Any]]:
    if any(not isinstance(x, str) or not x.strip()
           for x in (taxonomy, taxonomy_version, source)):
        raise ValueError("taxonomy, taxonomy_version and source are required")
    stamp = collected_at or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        raise ValueError("collected_at must be timezone-aware")
    output, seen = [], set()
    for raw in records:
        code = str(raw.get("concept_code") or "").strip()
        name = str(raw.get("concept_name") or "").strip()
        if not code or not name:
            raise ValueError("concept_code and concept_name are required")
        key = code
        if key in seen:
            raise ValueError(f"duplicate concept: {key}")
        seen.add(key)
        output.append({
            "taxonomy": taxonomy, "taxonomy_version": taxonomy_version,
            "concept_code": code, "concept_name": name,
            "source": source,
            "source_record_id": (str(raw["source_record_id"])
                                 if raw.get("source_record_id") is not None else None),
            "collected_at": stamp,
        })
        if len(output) > max_rows:
            raise ValueError(f"concept master exceeds max_rows={max_rows}")
    if not output:
        raise ValueError("concept master is empty")
    return sorted(output, key=lambda r: r["concept_code"])


def normalize_concept_member_snapshot(
    records: Iterable[Mapping[str, Any]], *, taxonomy: str,
    taxonomy_version: str, concept_code: str, snapshot_date: date,
    source: str, member_code_field: str = "member_code",
    collected_at: datetime | None = None, available_at: datetime | None = None,
    max_rows: int = 100_000,
) -> list[dict[str, Any]]:
    if any(not isinstance(x, str) or not x.strip()
           for x in (taxonomy, taxonomy_version, concept_code, source)):
        raise ValueError("taxonomy, version, concept_code and source are required")
    if type(snapshot_date) is not date:
        raise TypeError("snapshot_date must be datetime.date")
    if max_rows < 1:
        raise ValueError("max_rows must be positive")
    collected = collected_at or datetime.now(timezone.utc)
    available = available_at or collected
    if collected.tzinfo is None or available.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    output, seen = [], set()
    for raw in records:
        if not isinstance(raw, Mapping):
            raise TypeError("concept membership rows must be mappings")
        member = _code(raw.get(member_code_field))
        if member in seen:
            raise ValueError(f"duplicate concept member: {member}")
        seen.add(member)
        output.append({
            "taxonomy": taxonomy, "taxonomy_version": taxonomy_version,
            "concept_code": concept_code, "member_code": member,
            "snapshot_date": snapshot_date, "source": source,
            "source_update_date": (_day(raw["source_update_date"], "source_update_date")
                                   if raw.get("source_update_date") else None),
            "source_record_id": (str(raw["source_record_id"])
                                 if raw.get("source_record_id") is not None else None),
            "available_at": available, "collected_at": collected,
        })
        if len(output) > max_rows:
            raise ValueError(f"concept snapshot exceeds max_rows={max_rows}")
    if not output:
        raise ValueError("concept snapshot is empty")
    return sorted(output, key=lambda r: r["member_code"])


def normalize_effective_concept_membership(
    records: Iterable[Mapping[str, Any]], *, taxonomy: str,
    taxonomy_version: str, source: str,
) -> list[dict[str, Any]]:
    output, seen = [], set()
    for raw in records:
        concept = str(raw.get("concept_code") or "").strip()
        member = _code(raw.get("member_code"))
        start = _day(raw.get("valid_from"), "valid_from")
        end = _day(raw["valid_to"], "valid_to") if raw.get("valid_to") else None
        if not concept:
            raise ValueError("concept_code is required")
        if end is not None and end <= start:
            raise ValueError("valid_to must be later than valid_from")
        available, collected = raw.get("available_at"), raw.get("collected_at")
        if available is None or collected is None:
            raise ValueError("effective membership requires source evidence timestamps")
        if available.tzinfo is None or collected.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        key = (concept, member, start)
        if key in seen:
            raise ValueError(f"duplicate effective concept membership: {key}")
        seen.add(key)
        output.append({
            "taxonomy": taxonomy, "taxonomy_version": taxonomy_version,
            "concept_code": concept, "member_code": member,
            "valid_from": start, "valid_to": end, "source": source,
            "temporal_precision": "effective_interval",
            "available_at": available, "collected_at": collected,
            "source_record_ids_json": raw.get("source_record_ids_json"),
        })
    return output


def reconcile_concept_snapshots(
    snapshots: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[tuple, dict[date, set[str]]] = defaultdict(lambda: defaultdict(set))
    rows_by_group: dict[tuple, list[Mapping[str, Any]]] = defaultdict(list)
    for row in snapshots:
        required = ("taxonomy", "taxonomy_version", "concept_code",
                    "member_code", "snapshot_date", "source")
        missing = [f for f in required if row.get(f) is None]
        if missing:
            raise ValueError(f"snapshot row missing fields: {missing}")
        group = tuple(row[f] for f in ("taxonomy", "taxonomy_version", "concept_code", "source"))
        day, member = _day(row["snapshot_date"], "snapshot_date"), _code(row["member_code"])
        if member in groups[group][day]:
            raise ValueError(f"duplicate member in snapshot: {group}/{day}/{member}")
        groups[group][day].add(member)
        rows_by_group[group].append(row)
    output = []
    for group, by_day in groups.items():
        dates = sorted(by_day)
        members = sorted(set().union(*by_day.values()))
        for member in members:
            start = None
            for day in dates:
                if member in by_day[day] and start is None:
                    start = day
                elif member not in by_day[day] and start is not None:
                    evidence = [r for r in rows_by_group[group]
                                if r["member_code"] == member
                                and start <= _day(r["snapshot_date"], "snapshot_date") < day]
                    output.append({
                        "taxonomy": group[0], "taxonomy_version": group[1],
                        "concept_code": group[2], "source": group[3],
                        "member_code": member, "observed_from": start,
                        "observed_to": day, "temporal_precision": "snapshot_only",
                        "available_at": max((r["available_at"] for r in evidence
                                             if r.get("available_at") is not None), default=None),
                        "collected_at": max((r["collected_at"] for r in evidence
                                             if r.get("collected_at") is not None), default=None),
                    })
                    start = None
            if start is not None:
                evidence = [r for r in rows_by_group[group]
                            if r["member_code"] == member
                            and _day(r["snapshot_date"], "snapshot_date") >= start]
                output.append({
                    "taxonomy": group[0], "taxonomy_version": group[1],
                    "concept_code": group[2], "source": group[3],
                    "member_code": member, "observed_from": start,
                    "observed_to": None, "temporal_precision": "snapshot_only",
                    "available_at": max((r["available_at"] for r in evidence
                                         if r.get("available_at") is not None), default=None),
                    "collected_at": max((r["collected_at"] for r in evidence
                                         if r.get("collected_at") is not None), default=None),
                })
    return sorted(output, key=lambda r: (r["taxonomy"], r["taxonomy_version"],
        r["concept_code"], r["member_code"], r["source"], r["observed_from"]))


def query_concept_members_as_of(
    rows: Iterable[Mapping[str, Any]], *, taxonomy: str, taxonomy_version: str,
    concept_code: str, as_of_date: date, knowledge_cutoff: datetime | None = None,
) -> list[dict[str, Any]]:
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be datetime.date")
    if knowledge_cutoff is not None and knowledge_cutoff.tzinfo is None:
        raise ValueError("knowledge_cutoff must be timezone-aware")
    selected = []
    for row in rows:
        if (row.get("taxonomy") != taxonomy or row.get("taxonomy_version") != taxonomy_version
                or row.get("concept_code") != concept_code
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
    members = [r["member_code"] for r in selected]
    if len(members) != len(set(members)):
        raise ValueError("overlapping effective concept intervals; PIT result is ambiguous")
    return selected


def normalize_akshare_concept_master(
    records: Iterable[Mapping[str, Any]], *, collected_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Map the documented Eastmoney display columns into the concept master contract."""
    mapped = []
    for row in records:
        mapped.append({
            "concept_code": row.get("板块代码"),
            "concept_name": row.get("板块名称"),
            "source_record_id": row.get("板块代码"),
        })
    return normalize_concept_master(
        mapped, taxonomy="eastmoney_concept", taxonomy_version="provider_current",
        source="akshare", collected_at=collected_at,
    )


def fetch_akshare_concept_names() -> list[dict[str, Any]]:
    """Fetch current Eastmoney concept names; this is not a historical taxonomy."""
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for concept master collection") from exc
    frame = ak.stock_board_concept_name_em()
    if frame is None or frame.empty:
        raise ValueError("AKShare returned an empty concept master")
    return frame.to_dict(orient="records")


def fetch_akshare_concept_members(concept_name: str) -> list[dict[str, Any]]:
    """Fetch one current concept constituent list; never requests historical data."""
    if not isinstance(concept_name, str) or not concept_name.strip():
        raise ValueError("concept_name is required")
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for concept membership collection") from exc
    frame = ak.stock_board_concept_cons_em(symbol=concept_name)
    if frame is None or frame.empty:
        raise ValueError(f"AKShare returned no members for concept {concept_name!r}")
    return frame.to_dict(orient="records")


class ConceptMemberSnapshotCollector(BaseCollector):
    """Bounded provider-neutral collector for selected concept snapshots."""
    dataset_name = "concept_member_snapshots"

    def __init__(self, source_id: str,
                 fetch_one: Callable[[str], Iterable[Mapping[str, Any]]],
                 *, member_code_column: str):
        if source_id not in {"akshare", "tqcenter", "baostock"}:
            raise ValueError("unsupported concept membership source")
        if not callable(fetch_one) or not member_code_column:
            raise ValueError("fetch_one and member_code_column are required")
        self.source_id, self.fetch_one = source_id, fetch_one
        self.member_code_column = member_code_column

    def collect(self, request):
        params = request.parameters
        codes = params.get("concept_codes")
        if not isinstance(codes, list) or not codes or len(codes) > 20 or len(codes) != len(set(codes)):
            raise ValueError("concept_codes must contain 1..20 unique selected concepts")
        snapshot_date = params.get("snapshot_date")
        if type(snapshot_date) is not date:
            raise TypeError("snapshot_date must be datetime.date")
        max_rows = int(params.get("max_rows", 10_000))
        if max_rows < 1:
            raise ValueError("max_rows must be positive")
        names = params.get("concept_name_by_code", {})
        total = 0
        for concept_code in codes:
            if total >= max_rows:
                raise ValueError(f"concept snapshot batch exceeds max_rows={max_rows}")
            name = names.get(concept_code, concept_code)
            seen = set()
            for raw in self.fetch_one(name):
                member_raw = raw.get(self.member_code_column) if isinstance(raw, Mapping) else None
                member = _code(member_raw)
                if member in seen:
                    raise ValueError(f"duplicate concept member: {concept_code}/{member}")
                seen.add(member)
                total += 1
                if total > max_rows:
                    raise ValueError(f"concept snapshot batch exceeds max_rows={max_rows}")
                yield {
                    "concept_code": concept_code,
                    "concept_name": name,
                    "member_code": member_raw,
                    "source_record_id": raw.get("source_record_id"),
                    "source_update_date": raw.get("source_update_date"),
                }