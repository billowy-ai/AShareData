"""Cross-source and temporal audits for index constituent snapshots."""
from __future__ import annotations
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

_SUPPORTED_SOURCES = {"baostock", "akshare", "tqcenter", "tdx_f10"}

def _canonical_code(value: Any) -> bool:
    if not isinstance(value, str) or "." not in value:
        return False
    code, exchange = value.rsplit(".", 1)
    return len(code) == 6 and code.isdigit() and exchange in {"SH", "SZ", "BJ"}

def _as_date(value: Any, field: str) -> date | None:
    if value is None: return None
    if type(value) is date: return value
    if isinstance(value, str):
        try: return date.fromisoformat(value[:10])
        except ValueError as exc: raise ValueError(f"{field} must be an ISO date") from exc
    raise ValueError(f"{field} must be a date or ISO date string")

def _weight(value: Any) -> Decimal | None:
    if value is None: return None
    try: result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc: raise ValueError("weight must be numeric or None") from exc
    if not result.is_finite() or result < 0: raise ValueError("weight must be finite and non-negative")
    return result

def _normalized_rows(source_rows: Mapping[str, Iterable[Mapping[str, Any]]]):
    if not source_rows: raise ValueError("at least one source is required")
    grouped = defaultdict(lambda: defaultdict(dict))
    for source, rows in source_rows.items():
        if source not in _SUPPORTED_SOURCES: raise ValueError(f"unsupported constituent source: {source}")
        count = 0
        for row in rows:
            if not isinstance(row, Mapping): raise TypeError("constituent snapshot rows must be mappings")
            index_code, member = row.get("index_code"), row.get("security_code")
            snap = _as_date(row.get("snapshot_date"), "snapshot_date")
            if not _canonical_code(index_code) or not _canonical_code(member) or snap is None:
                raise ValueError("rows require canonical index_code, security_code and snapshot_date")
            if row.get("source") not in (None, source): raise ValueError("row source does not match source_rows key")
            if member in grouped[(index_code, snap)][source]: raise ValueError(f"duplicate constituent: {source} {index_code} {snap} {member}")
            _weight(row.get("weight"))
            grouped[(index_code, snap)][source][member] = row
            count += 1
    return grouped

def reconcile_index_constituent_snapshots(
    source_rows: Mapping[str, Iterable[Mapping[str, Any]]], *,
    large_change_ratio: Decimal | float = Decimal("0.20"),
    expected_index_codes: Iterable[str] | None = None,
    expected_snapshot_dates: Iterable[date] | None = None,
) -> dict[str, Any]:
    """Compare exact-date snapshots; never infer membership validity dates."""
    ratio = Decimal(str(large_change_ratio))
    if not ratio.is_finite() or ratio < 0: raise ValueError("large_change_ratio must be finite and non-negative")
    if (expected_index_codes is None) != (expected_snapshot_dates is None):
        raise ValueError("expected_index_codes and expected_snapshot_dates must be supplied together")
    # Materialize once so generators can be checked and then normalized safely.
    source_rows = {source: list(rows) for source, rows in source_rows.items()}
    if expected_index_codes is None and any(not rows for rows in source_rows.values()):
        raise ValueError("no constituent rows; empty provider snapshots require an explicit expected grid")
    grouped = _normalized_rows(source_rows)
    sources = sorted(source_rows)
    comparisons, coverage, temporal = [], [], []
    histories = defaultdict(lambda: defaultdict(list))
    for (index_code, snap), observations in sorted(grouped.items()):
        observed = sorted(observations)
        missing = sorted(set(sources) - set(observed))
        member_sets = {src: set(observations[src]) for src in observed}
        counts = {src: len(members) for src, members in member_sets.items()}
        union = set().union(*member_sets.values())
        intersection = set.intersection(*member_sets.values())
        diffs = {}
        for src in observed:
            members = member_sets[src]
            diffs[src] = {"missing_members_vs_union": sorted(union-members), "extra_members_vs_intersection": sorted(members-intersection)}
            update_dates = sorted({d.isoformat() for d in (_as_date(observations[src][m].get("source_update_date"), "source_update_date") for m in members) if d})
            coverage.append({"source":src,"index_code":index_code,"snapshot_date":snap.isoformat(),"member_count":len(members),"weighted_member_count":sum(observations[src][m].get("weight") is not None for m in members),"source_update_dates":update_dates})
            histories[src][index_code].append((snap,members))
        weight_diffs = []
        for member in sorted(union):
            declared = {}
            for src in observed:
                row = observations[src].get(member)
                unit = row.get("weight_unit") if row else None
                if row and row.get("weight") is not None and unit and unit != "provider_native":
                    declared[src] = (unit,_weight(row["weight"]))
            if len(declared)>1 and len({v[0] for v in declared.values()})==1 and len({v[1] for v in declared.values()})>1:
                weight_diffs.append({"security_code":member,"unit":next(iter(declared.values()))[0],"values":{s:str(v[1]) for s,v in declared.items()}})
        same = all(x == next(iter(member_sets.values())) for x in member_sets.values())
        membership_mismatch = len(member_sets) > 1 and not same
        status = "single_source" if len(sources)==1 else (
            "mismatch" if membership_mismatch or weight_diffs else (
                "coverage_gap" if missing else "matched"
            )
        )
        comparisons.append({"index_code":index_code,"snapshot_date":snap.isoformat(),"comparison_status":status,"source_ids":observed,"missing_source_ids":missing,"source_coverage_ratio":str(Decimal(len(observed))/Decimal(len(sources))),"member_counts":counts,"union_member_count":len(union),"intersection_member_count":len(intersection),"symmetric_difference_count":len(union)-len(intersection),"membership_mismatch":membership_mismatch,"source_differences":diffs,"comparable_weight_differences":weight_diffs})
    expected_grid = []
    if expected_index_codes is not None:
        index_codes = tuple(expected_index_codes)
        snapshot_dates = tuple(expected_snapshot_dates or ())
        if not index_codes or len(set(index_codes)) != len(index_codes):
            raise ValueError("expected_index_codes must be non-empty and unique")
        if not snapshot_dates or any(type(day) is not date for day in snapshot_dates):
            raise ValueError("expected_snapshot_dates must be non-empty date values")
        if len(set(snapshot_dates)) != len(snapshot_dates):
            raise ValueError("expected_snapshot_dates must be unique")
        for code in index_codes:
            if not _canonical_code(code):
                raise ValueError(f"invalid expected index code: {code!r}")
        expected_grid = [(code, day) for code in sorted(index_codes) for day in sorted(snapshot_dates)]
        present_keys = {(item["index_code"], date.fromisoformat(item["snapshot_date"])) for item in comparisons}
        for index_code, snapshot_day in expected_grid:
            if (index_code, snapshot_day) not in present_keys:
                comparisons.append({
                    "index_code": index_code, "snapshot_date": snapshot_day.isoformat(),
                    "comparison_status": "coverage_gap", "source_ids": [],
                    "missing_source_ids": sources, "source_coverage_ratio": "0",
                    "member_counts": {}, "union_member_count": 0, "intersection_member_count": 0,
                    "symmetric_difference_count": 0, "membership_mismatch": False,
                    "source_differences": {}, "comparable_weight_differences": [],
                })
        comparisons.sort(key=lambda item: (item["index_code"], item["snapshot_date"]))

    for src, indices in histories.items():
        for index_code, snapshots in indices.items():
            snapshots.sort(key=lambda x:x[0])
            for (prev_day,prev),(day,current) in zip(snapshots,snapshots[1:]):
                added,removed=sorted(current-prev),sorted(prev-current)
                change=Decimal(len(added)+len(removed))/Decimal(max(len(prev),1))
                temporal.append({"source":src,"index_code":index_code,"previous_snapshot_date":prev_day.isoformat(),"snapshot_date":day.isoformat(),"previous_member_count":len(prev),"member_count":len(current),"added_members":added,"removed_members":removed,"added_count":len(added),"removed_count":len(removed),"change_ratio":str(change),"large_change":bool(change and change>=ratio),"effective_date_inferred":False})
    missing_snapshot_keys=[{"index_code":x["index_code"],"snapshot_date":x["snapshot_date"]} for x in comparisons if not x["source_ids"]]
    counts={"snapshot_groups":len(comparisons),"matched":sum(x["comparison_status"]=="matched" for x in comparisons),"mismatch":sum(x["comparison_status"]=="mismatch" for x in comparisons),"coverage_gap":sum(bool(x["missing_source_ids"]) for x in comparisons),"missing_snapshot_groups":len(missing_snapshot_keys),"expected_snapshot_groups":len(expected_grid) if expected_grid else None,"snapshot_coverage_ratio":(str(Decimal(len(expected_grid)-len(missing_snapshot_keys))/Decimal(len(expected_grid))) if expected_grid else None),"single_source":sum(x["comparison_status"]=="single_source" for x in comparisons),"temporal_changes":len(temporal),"large_temporal_changes":sum(x["large_change"] for x in temporal)}
    return {"report_type":"index_constituent_snapshot_reconciliation","input_sources":sources,"snapshot_comparisons":comparisons,"coverage":coverage,"temporal_changes":temporal,"missing_snapshot_keys":missing_snapshot_keys,"expected_snapshot_keys":[{"index_code":code,"snapshot_date":day.isoformat()} for code,day in expected_grid],"counts":counts,"semantics":{"snapshot_date_is_effective_date":False,"source_update_date_is_effective_date":False,"provider_native_weights_compared_cross_source":False,"source_disagreement_is_not_automatically_data_error":True,"expected_snapshot_grid_is_user_declared_not_inferred":True}}
