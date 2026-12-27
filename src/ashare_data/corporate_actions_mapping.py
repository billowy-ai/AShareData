"""Source-specific corporate-action mappings into the canonical per-share model.

RAW provider records must be retained independently. These functions only map
verified source semantics; they never infer missing dates, amounts or ratios.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from .security_master import optional_date

CORPORATE_ACTION_MAPPING_VERSION = "1.1.0"
_ECONOMIC_FIELDS = (
    "cash_dividend_per_share", "bonus_share_ratio", "transfer_share_ratio",
    "share_bonus_ratio", "rights_issue_ratio", "rights_issue_price",
)
_COMPARISON_DATE_FIELDS = (
    "announcement_date", "record_date", "pay_date",
)


def _value(payload: Mapping[str, Any], key: str) -> Any:
    value = payload.get(key)
    if value is None or str(value).strip() in {"", "--", "nan", "NaN", "None", "null"}:
        return None
    return value


def _decimal(value: Any, field: str) -> Decimal | None:
    if value is None:
        return None
    try:
        result = Decimal(str(value).replace(",", "").replace("%", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be numeric, got {value!r}") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return result


def _comparison_value(field: str, value: Any) -> Any:
    """Normalize equivalent decimal/date representations before conflict checks."""
    if field in _ECONOMIC_FIELDS:
        return Decimal(str(value))
    if field in _COMPARISON_DATE_FIELDS or field in (
        "plan_announcement_date", "implementation_announcement_date",
        "share_credit_date", "bonus_share_listing_date",
    ):
        return optional_date(value)
    return str(value)


def _same_canonical_value(field: str, left: Any, right: Any) -> bool:
    return _comparison_value(field, left) == _comparison_value(field, right)

def _fingerprint(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _action_type(cash: Decimal | None, bonus: Decimal | None,
                 transfer: Decimal | None, rights: Decimal | None = None,
                 share_bonus: Decimal | None = None) -> str:
    present = [
        cash is not None and cash != 0,
        bonus is not None and bonus != 0,
        transfer is not None and transfer != 0,
        rights is not None and rights != 0,
        share_bonus is not None and share_bonus != 0,
    ]
    count = sum(present)
    if count == 0:
        return "unknown"
    if count > 1:
        return "combined"
    return ("cash_dividend" if present[0] else
            "bonus_share" if present[1] else
            "transfer_share" if present[2] else
            "rights_issue" if present[3] else "share_distribution")


def map_akshare_cninfo_dividend_row(
    security_code: str, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Map CNINFO ratios stated per 10 shares to canonical per-share units."""
    if not isinstance(payload, Mapping):
        raise TypeError("AKShare CNINFO payload must be a mapping")
    cash_10 = _decimal(_value(payload, "派息比例"), "派息比例")
    bonus_10 = _decimal(_value(payload, "送股比例"), "送股比例")
    transfer_10 = _decimal(_value(payload, "转增比例"), "转增比例")
    cash = cash_10 / Decimal("10") if cash_10 is not None else None
    bonus = bonus_10 / Decimal("10") if bonus_10 is not None else None
    transfer = transfer_10 / Decimal("10") if transfer_10 is not None else None
    source_record_id = "akshare-cninfo:" + _fingerprint(payload)
    return {
        "security_code": security_code,
        "action_type": _action_type(cash, bonus, transfer),
        "announcement_date": optional_date(_value(payload, "实施方案公告日期")),
        "plan_announcement_date": None,
        "implementation_announcement_date": optional_date(_value(payload, "实施方案公告日期")),
        "share_credit_date": optional_date(_value(payload, "股份到账日")),
        "bonus_share_listing_date": None,
        "record_date": optional_date(_value(payload, "股权登记日")),
        "ex_date": optional_date(_value(payload, "除权日")),
        "pay_date": optional_date(_value(payload, "派息日")),
        "cash_dividend_per_share": cash,
        "bonus_share_ratio": bonus,
        "transfer_share_ratio": transfer,
        "rights_issue_ratio": None,
        "share_bonus_ratio": None,
        "rights_issue_price": None,
        "currency": "CNY",
        "revision_id": _fingerprint(payload),
        "source_record_id": source_record_id,
    }


def map_baostock_dividend_row(
    security_code: str, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Map BaoStock's already-per-share dividend fields without rescaling."""
    if not isinstance(payload, Mapping):
        raise TypeError("BaoStock dividend payload must be a mapping")
    cash = _decimal(_value(payload, "dividCashPsBeforeTax"), "dividCashPsBeforeTax")
    bonus = _decimal(_value(payload, "dividStocksPs"), "dividStocksPs")
    transfer = _decimal(_value(payload, "dividReserveToStockPs"), "dividReserveToStockPs")
    source_record_id = "baostock-dividend:" + _fingerprint(payload)
    return {
        "security_code": security_code,
        "action_type": _action_type(cash, bonus, transfer),
        "announcement_date": optional_date(_value(payload, "dividPlanDate")),
        "plan_announcement_date": optional_date(_value(payload, "dividPlanAnnounceDate")),
        "implementation_announcement_date": optional_date(_value(payload, "dividPlanDate")),
        "share_credit_date": None,
        "bonus_share_listing_date": optional_date(_value(payload, "dividStockMarketDate")),
        "record_date": optional_date(_value(payload, "dividRegistDate")),
        "ex_date": optional_date(_value(payload, "dividOperateDate")),
        "pay_date": optional_date(_value(payload, "dividPayDate")),
        "cash_dividend_per_share": cash,
        "bonus_share_ratio": bonus,
        "transfer_share_ratio": transfer,
        "rights_issue_ratio": None,
        "share_bonus_ratio": None,
        "rights_issue_price": None,
        "currency": "CNY",
        "revision_id": _fingerprint(payload),
        "source_record_id": source_record_id,
    }


def map_tqcenter_dividend_row(
    security_code: str, payload: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Map TQCenter Type=1 ex-rights rows; leave other Type codes RAW-only."""
    if not isinstance(payload, Mapping):
        raise TypeError("TQCenter dividend payload must be a mapping")
    raw_type = _value(payload, "Type")
    if raw_type is None:
        raise ValueError("TQCenter dividend row is missing Type")
    try:
        type_decimal = Decimal(str(raw_type))
        if not type_decimal.is_finite() or type_decimal != type_decimal.to_integral_value():
            raise ValueError
        type_code = int(type_decimal)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"TQCenter Type must be an integer, got {raw_type!r}") from exc
    # Provider documentation describes 11 as share expansion/contraction and
    # 15 as a restatement. Their precise economic interpretation is not yet
    # validated, so do not turn them into cash/share ratios.
    if type_code != 1:
        return None

    cash_10 = _decimal(_value(payload, "Bonus"), "Bonus")
    share_bonus_10 = _decimal(_value(payload, "ShareBonus"), "ShareBonus")
    rights_10 = _decimal(_value(payload, "Allotment"), "Allotment")
    cash = cash_10 / Decimal("10") if cash_10 is not None else None
    share_bonus = share_bonus_10 / Decimal("10") if share_bonus_10 is not None else None
    rights = rights_10 / Decimal("10") if rights_10 is not None else None
    rights_price = _decimal(_value(payload, "AllotPrice"), "AllotPrice")
    if rights is None or rights == 0:
        rights_price = None
    source_record_id = "tqcenter-dividend:" + _fingerprint(payload)
    return {
        "security_code": security_code,
        "action_type": _action_type(cash, None, None, rights, share_bonus),
        "announcement_date": None,
        "plan_announcement_date": None,
        "implementation_announcement_date": None,
        "record_date": None,
        "ex_date": optional_date(_value(payload, "Date")),
        "pay_date": None,
        "share_credit_date": None,
        "bonus_share_listing_date": None,
        "cash_dividend_per_share": cash,
        "bonus_share_ratio": None,
        "transfer_share_ratio": None,
        "share_bonus_ratio": share_bonus,
        "rights_issue_ratio": rights,
        "rights_issue_price": rights_price,
        "currency": "CNY",
        "revision_id": _fingerprint(payload),
        "source_record_id": source_record_id,
    }


def map_tqcenter_dividend_rows(
    records: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return Type=1 rows only; unsupported Type codes remain available in RAW."""
    output = []
    for row in records:
        payload = row.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError("TQCenter collector row is missing source_payload")
        mapped = map_tqcenter_dividend_row(row["security_code"], payload)
        if mapped is not None:
            output.append(mapped)
    return output


def map_akshare_cninfo_dividend_rows(
    records: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Map collector envelopes returned by AKShareDividendHistoryCollector."""
    output = []
    for row in records:
        payload = row.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError("AKShare collector row is missing source_payload")
        output.append(map_akshare_cninfo_dividend_row(row["security_code"], payload))
    return output


def map_baostock_dividend_rows(
    records: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Map BaoStock collector rows, excluding the envelope security_code."""
    output = []
    for row in records:
        payload = {key: value for key, value in row.items() if key != "security_code"}
        output.append(map_baostock_dividend_row(row["security_code"], payload))
    return output



def compare_corporate_action_sources(
    records: list[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare overlapping provider facts without merging or choosing a winner.

    Events are grouped by security and ex-date. Ambiguous multiple rows from one
    provider are reported, not summed. Missing fields are partial coverage;
    conflicting non-null values are explicit conflicts.
    """
    from itertools import combinations

    grouped: dict[tuple[str, date], list[Mapping[str, Any]]] = {}
    unmatched_no_ex_date = 0
    for row in records:
        ex_date = optional_date(row.get("ex_date"))
        if ex_date is None:
            unmatched_no_ex_date += 1
            continue
        key = (str(row.get("security_code") or ""), ex_date)
        grouped.setdefault(key, []).append(row)

    events = []
    for (security_code, ex_date), group in sorted(grouped.items()):
        by_source: dict[str, list[Mapping[str, Any]]] = {}
        for row in group:
            by_source.setdefault(str(row.get("source") or "unknown"), []).append(row)
        if len(by_source) < 2:
            continue
        if any(len(rows) != 1 for rows in by_source.values()):
            events.append({
                "security_code": security_code, "ex_date": ex_date,
                "status": "ambiguous_multiple_rows",
                "sources": sorted(by_source),
                "source_record_ids": sorted(
                    str(row.get("source_record_id") or "") for row in group
                ),
                "compared_fields": [], "missing_values": [], "conflicts": [],
            })
            continue

        compared_fields: set[str] = set()
        missing_values: list[str] = []
        conflicts: list[dict[str, Any]] = []
        source_pairs = list(combinations(sorted(by_source), 2))
        for left_source, right_source in source_pairs:
            left, right = by_source[left_source][0], by_source[right_source][0]
            for field in (*_ECONOMIC_FIELDS, *_COMPARISON_DATE_FIELDS):
                lv, rv = left.get(field), right.get(field)
                if lv is None and rv is None:
                    continue
                if lv is None or rv is None:
                    missing_values.append(f"{field}:{left_source if lv is None else right_source}")
                    continue
                compared_fields.add(field)
                if field in _ECONOMIC_FIELDS:
                    try:
                        equal = Decimal(str(lv)) == Decimal(str(rv))
                    except (InvalidOperation, ValueError):
                        equal = False
                else:
                    equal = optional_date(lv) == optional_date(rv)
                if not equal:
                    conflicts.append({
                        "field": field, left_source: str(lv), right_source: str(rv)
                    })

        status = (
            "conflict" if conflicts else
            "partial_match" if missing_values else
            "matched" if compared_fields else "insufficient_overlap"
        )
        events.append({
            "security_code": security_code, "ex_date": ex_date,
            "status": status, "sources": sorted(by_source),
            "source_record_ids": sorted(
                str(row.get("source_record_id") or "") for row in group
            ),
            "compared_fields": sorted(compared_fields),
            "missing_values": sorted(set(missing_values)),
            "conflicts": conflicts,
        })

    counts = {
        status: sum(1 for event in events if event["status"] == status)
        for status in (
            "matched", "partial_match", "conflict",
            "ambiguous_multiple_rows", "insufficient_overlap",
        )
    }
    return {
        "events": events,
        "event_count": len(events),
        "unmatched_no_ex_date": unmatched_no_ex_date,
        "counts": counts,
    }



def reconcile_corporate_action_facts(
    records: list[Mapping[str, Any]],
    *,
    source_priority: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Collapse provider observations into one canonical fact per business event.

    Provider rows are evidence, not independent business facts. Rows are grouped
    by security/ex-date; undated plans use security + announcement date + action
    type. Non-null values complement one another. Conflicting non-null values
    are reported and the event is quarantined rather than silently overwritten.
    """
    priority = dict(source_priority or {})
    grouped: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    unmatched: list[Mapping[str, Any]] = []
    for row in records:
        ex_date = optional_date(row.get("ex_date"))
        if ex_date is not None:
            key = (str(row.get("security_code") or ""), "ex_date", ex_date)
        else:
            announcement = optional_date(
                row.get("implementation_announcement_date")
                or row.get("announcement_date")
                or row.get("plan_announcement_date")
            )
            if announcement is None:
                unmatched.append(row)
                continue
            key = (str(row.get("security_code") or ""), "plan",
                   announcement, str(row.get("action_type") or "unknown"))
        grouped.setdefault(key, []).append(row)

    canonical: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    merged_fields = (*_ECONOMIC_FIELDS, *_COMPARISON_DATE_FIELDS,
                     "plan_announcement_date", "implementation_announcement_date",
                     "share_credit_date", "bonus_share_listing_date", "currency")
    for key, observations in sorted(grouped.items(), key=lambda item: str(item[0])):
        by_source: dict[str, list[Mapping[str, Any]]] = {}
        for row in observations:
            by_source.setdefault(str(row.get("source") or "unknown"), []).append(row)
        if any(len(rows) > 1 for rows in by_source.values()):
            conflicts.append({"business_key": key, "status": "ambiguous_same_source",
                              "observations": len(observations),
                              "sources": sorted(by_source)})
            continue
        if len(by_source) > 1:
            # A shared ex-date alone is not enough evidence to merge different
            # provider events. Require at least one additional shared date or
            # comparable economic component across all providers. Treat
            # TQCenter's aggregate share_bonus as the same comparison concept
            # as AKShare/BaoStock bonus + transfer ratios.
            source_rows = [rows[0] for rows in by_source.values()]
            shared_date_fields = (
                "announcement_date", "record_date", "pay_date",
                "plan_announcement_date", "implementation_announcement_date",
                "share_credit_date", "bonus_share_listing_date",
            )
            has_shared_identity = any(
                all(row.get(field) is not None for row in source_rows)
                for field in shared_date_fields
            )
            cash_values = [row.get("cash_dividend_per_share") for row in source_rows]
            has_shared_cash = all(value is not None for value in cash_values)
            share_totals = []
            for row in source_rows:
                components = [
                    row.get("bonus_share_ratio"), row.get("transfer_share_ratio"),
                    row.get("share_bonus_ratio"),
                ]
                share_totals.append(
                    sum((value for value in components if value is not None), Decimal("0"))
                    if any(value is not None for value in components) else None
                )
            has_shared_shares = all(value is not None for value in share_totals)
            rights_values = [row.get("rights_issue_ratio") for row in source_rows]
            has_shared_rights = all(value is not None for value in rights_values)
            if not (has_shared_identity or has_shared_cash or has_shared_shares or has_shared_rights):
                conflicts.append({
                    "business_key": key, "status": "insufficient_overlap",
                    "observations": len(observations), "sources": sorted(by_source),
                })
                continue
        merged: dict[str, Any] = {
            "security_code": observations[0]["security_code"],
            "ex_date": optional_date(observations[0].get("ex_date")),
        }
        field_conflicts = []
        for field in merged_fields:
            values: dict[str, Any] = {}
            for row in observations:
                value = row.get(field)
                if value is not None:
                    normalized = optional_date(value) if field in (
                        "announcement_date", "record_date", "pay_date",
                        "plan_announcement_date", "implementation_announcement_date",
                        "share_credit_date", "bonus_share_listing_date"
                    ) else value
                    values.setdefault(str(row.get("source") or "unknown"), normalized)
            distinct = {_comparison_value(field, value) for value in values.values()}
            if len(distinct) > 1:
                field_conflicts.append({"field": field, "values": {
                    source: str(value) for source, value in values.items()
                }})
            elif values:
                merged[field] = next(iter(values.values()))
            else:
                merged[field] = None
        # Reconcile aggregate TQCenter share_bonus against the split
        # bonus/transfer representation used by AKShare and BaoStock. Keeping
        # both representations would double-count the same shares downstream.
        source_share_totals = {}
        has_aggregate_share_source = False
        has_split_share_source = False
        for source, rows in by_source.items():
            row = rows[0]
            aggregate = row.get("share_bonus_ratio")
            bonus = row.get("bonus_share_ratio")
            transfer = row.get("transfer_share_ratio")
            if aggregate is not None:
                has_aggregate_share_source = True
                source_share_totals[source] = aggregate
            elif bonus is not None or transfer is not None:
                has_split_share_source = True
                source_share_totals[source] = (
                    (bonus or Decimal("0")) + (transfer or Decimal("0"))
                )
        distinct_share_totals = set(source_share_totals.values())
        if len(distinct_share_totals) > 1:
            field_conflicts.append({
                "field": "total_share_distribution_ratio",
                "values": {source: str(value) for source, value in source_share_totals.items()},
            })
        elif has_aggregate_share_source and has_split_share_source:
            # Preserve the richer split representation; aggregate source
            # remains visible in RAW and source lineage.
            merged["share_bonus_ratio"] = None

        if field_conflicts:
            conflicts.append({"business_key": key, "status": "field_conflict",
                              "sources": sorted(by_source),
                              "conflicts": field_conflicts})
            continue
        merged["action_type"] = _action_type(
            merged.get("cash_dividend_per_share"),
            merged.get("bonus_share_ratio"),
            merged.get("transfer_share_ratio"),
            merged.get("rights_issue_ratio"),
            merged.get("share_bonus_ratio"),
        )
        ordered_sources = sorted(by_source, key=lambda s: (priority.get(s, 1000), s))
        primary_source = ordered_sources[0]
        merged["source"] = primary_source
        merged["source_ids_json"] = json.dumps(sorted(by_source), ensure_ascii=False)
        merged["source_record_ids_json"] = json.dumps(sorted(
            str(row.get("source_record_id") or "")
            for row in observations if row.get("source_record_id")
        ), ensure_ascii=False)
        merged["reconciliation_status"] = (
            "multi_source_confirmed" if len(by_source) > 1 else "single_source"
        )
        merged["revision_id"] = _fingerprint({
            field: str(merged.get(field)) for field in
            ("security_code", "ex_date", *_ECONOMIC_FIELDS, *_COMPARISON_DATE_FIELDS)
        })
        # Stable identity is the business event, not the provider or its
        # current field completeness. A correction/enrichment revises the same
        # event in the canonical snapshot instead of creating a parallel fact.
        merged["action_id"] = "ca:" + _fingerprint({
            "business_key": [str(part) for part in key],
        })
        merged["source_record_id"] = None
        merged["collected_at"] = max(
            (row.get("collected_at") for row in observations
             if row.get("collected_at") is not None),
            default=None,
        )
        canonical.append(merged)
    return {
        "canonical_records": canonical,
        "conflicts": conflicts,
        "unmatched_observations": len(unmatched),
        "source_observation_count": len(records),
        "canonical_event_count": len(canonical),
    }


def prepare_corporate_actions_raw_rows(
    source: str, records: list[Mapping[str, Any]], *, collected_at: datetime,
    batch_id: str | None = None,
) -> list[dict[str, Any]]:
    """Wrap provider-native rows in a stable RAW envelope for Parquet storage."""
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    if source not in {"akshare", "baostock", "tqcenter"}:
        raise ValueError(f"unsupported corporate-action source: {source}")
    output = []
    for record in records:
        if not isinstance(record, Mapping):
            raise TypeError("provider records must be mappings")
        code = record.get("security_code")
        if not isinstance(code, str) or "." not in code:
            raise ValueError("provider record requires canonical security_code")
        # Preserve repeated observations across collection runs, even when the
        # provider returns an unchanged source row.
        raw_id = f"{source}:" + _fingerprint({
            "record": record, "collected_at": collected_at.astimezone(timezone.utc).isoformat(),
            "batch_id": batch_id,
        })
        output.append({
            "raw_record_id": raw_id,
            "security_code": code,
            "source": source,
            "source_endpoint": record.get("source_endpoint") or (
                "query_dividend_data" if source == "baostock" else
                "get_divid_factors" if source == "tqcenter" else None
            ),
            "source_payload_json": json.dumps(
                dict(record), ensure_ascii=False, sort_keys=True, default=str,
                separators=(",", ":")
            ),
            "collected_at": collected_at.astimezone(timezone.utc),
        })
    return output


def normalize_corporate_action_source_rows(
    source: str, records: list[Mapping[str, Any]], *, collected_at: datetime,
    start_date: date, end_date: date,
) -> list[dict[str, Any]]:
    """Map verified provider semantics, then apply the canonical domain normalizer."""
    from .corporate_actions import normalize_corporate_actions

    if source == "akshare":
        for row in records:
            if row.get("source_endpoint") != "stock_dividend_cninfo":
                raise ValueError("only AKShare stock_dividend_cninfo has a verified mapping")
        mapped = map_akshare_cninfo_dividend_rows(records)
    elif source == "baostock":
        mapped = map_baostock_dividend_rows(records)
    elif source == "tqcenter":
        mapped = map_tqcenter_dividend_rows(records)
    else:
        raise ValueError(f"unsupported corporate-action source: {source}")

    # AKShare returns full per-security history and BaoStock queries whole
    # calendar years. Preserve all fetched rows in RAW, but normalize only the
    # caller's exact requested date window. Undated plans remain NORMALIZED.
    mapped = [
        row for row in mapped
        if row.get("ex_date") is None or start_date <= row["ex_date"] <= end_date
    ]
    return normalize_corporate_actions(
        mapped, source=source, collected_at=collected_at,
        start_date=start_date, end_date=end_date,
    )




def normalize_reconciled_corporate_action_sources(
    source_records: Mapping[str, list[Mapping[str, Any]]],
    *,
    collected_at: datetime,
    start_date: date,
    end_date: date,
    source_priority: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Map all supplied providers, reconcile overlaps, and normalize one fact set.

    This is the shared pre-publication boundary: callers must pass all available
    source batches together. Conflicting or ambiguous events are returned
    separately and never leak into the canonical output.
    """
    from .corporate_actions import normalize_corporate_actions

    observations: list[dict[str, Any]] = []
    raw_observation_count = 0
    for source in sorted(source_records):
        records = source_records[source]
        raw_observation_count += len(records)
        mapped = normalize_corporate_action_source_rows(
            source, records, collected_at=collected_at,
            start_date=start_date, end_date=end_date,
        )
        observations.extend(mapped)
    reconciled = reconcile_corporate_action_facts(
        observations, source_priority=source_priority
    )
    canonical = normalize_corporate_actions(
        reconciled["canonical_records"],
        source="reconciled",
        collected_at=collected_at,
        start_date=start_date,
        end_date=end_date,
    ) if reconciled["canonical_records"] else []
    return {
        **reconciled,
        "canonical_records": canonical,
        "raw_observation_count": raw_observation_count,
        "mapped_observation_count": len(observations),
        "source_count": len(source_records),
    }


def _find_revision_predecessors(
    incoming: Mapping[str, Any],
    snapshot: Mapping[str, Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    """Find prior facts only through exact provider-record identity overlap.

    Ex-date corrections can change the canonical business key. Reuse an older
    action identity only when the same provider and exact source record ID
    connect the incoming observation to exactly one prior event.
    """
    try:
        incoming_sources = set(json.loads(incoming.get("source_ids_json") or "[]"))
        incoming_ids = set(json.loads(incoming.get("source_record_ids_json") or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not incoming_sources or not incoming_ids:
        return []
    matches = []
    for prior in snapshot.values():
        if prior.get("security_code") != incoming.get("security_code"):
            continue
        try:
            prior_sources = set(json.loads(prior.get("source_ids_json") or "[]"))
            prior_ids = set(json.loads(prior.get("source_record_ids_json") or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        # The schema stores provider IDs and record IDs as separate arrays,
        # not as paired tuples. Partial overlap across multi-source sets cannot
        # prove which record belongs to which provider, so never infer identity
        # from it. A singleton pair or identical complete sets is unambiguous.
        singleton_pair_match = (
            len(incoming_sources) == len(incoming_ids) == 1
            and incoming_sources == prior_sources
            and incoming_ids == prior_ids
        )
        complete_set_match = (
            incoming_sources == prior_sources
            and incoming_ids == prior_ids
        )
        if singleton_pair_match or complete_set_match:
            matches.append(prior)
    return matches


def _load_latest_normalized_snapshot(catalog: Any, data_root: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Read the latest canonical snapshot only; prior manifests are history."""
    from pathlib import Path
    import pyarrow.parquet as pq

    manifests = catalog.list_manifests("corporate_actions")
    if not manifests:
        return [], None
    latest = manifests[0]
    rows: list[dict[str, Any]] = []
    for item in catalog.list_files(latest["manifest_id"]):
        relative = Path(item["file_path"])
        if relative.suffix.lower() == ".parquet":
            path = Path(data_root) / relative
            if not path.is_file():
                raise FileNotFoundError(f"catalogued Parquet file is missing: {path}")
            rows.extend(pq.read_table(path).to_pylist())
    return rows, latest["manifest_id"]


def publish_reconciled_corporate_action_batch(
    source_records: Mapping[str, list[Mapping[str, Any]]], *,
    collected_at: datetime, start_date: date, end_date: date,
    run_id: str, data_root: str, manifest_root: str, catalog: Any,
    schema_registry_path: str, quality_rules_path: str, code_version: str,
    dataset_version: str = "1.0.0",
    source_priority: Mapping[str, int] | None = None,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Persist provider evidence separately and publish one canonical snapshot."""
    from pathlib import Path
    from .dataset_pipeline import build_dataset_table, publish_dataset
    from .quality.validator import QualityValidator

    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise ValueError("run_id must be a safe non-empty identifier")
    nonempty = {key: list(rows) for key, rows in source_records.items() if rows}
    if not nonempty:
        raise ValueError("source_records must contain at least one provider row")
    registry = Path(schema_registry_path)
    validator = QualityValidator(registry, quality_rules_path)
    root = Path(data_root)
    raw_manifests, raw_results = [], {}
    for source in sorted(nonempty):
        records = nonempty[source]
        raw_run_id = f"{run_id}-{source}-raw"
        raw_rows = prepare_corporate_actions_raw_rows(
            source, records, collected_at=collected_at, batch_id=run_id
        )
        raw_table, raw_report = build_dataset_table(
            raw_rows, dataset_name="corporate_actions_raw",
            registry_path=registry, validator=validator, run_id=raw_run_id,
            max_rows=max_rows,
        )
        raw_manifest, raw_path = publish_dataset(
            raw_table, dataset_name="corporate_actions_raw",
            path=root / "raw" / "corporate_actions_raw" / f"{run_id}-{source}.parquet",
            data_root=root, manifest_root=manifest_root, catalog=catalog,
            source_id=source, run_id=raw_run_id, dataset_version=dataset_version,
            schema_registry_path=registry, code_version=code_version,
            quality_report=raw_report,
            parameters={"source_mapping_status": "raw_preserved", "source": source},
        )
        raw_manifests.append(raw_manifest)
        raw_results[source] = {"manifest": raw_manifest, "path": raw_path,
                               "row_count": len(records)}

    if source_priority is None:
        from .metadata.source_registry import load_source_registry
        source_registry_path = registry.parent.parent / "sources" / "registry.yaml"
        if source_registry_path.is_file():
            source_registry = load_source_registry(source_registry_path)
            source_priority = {item["source_id"]: item["priority"]
                               for item in source_registry["sources"]}
    reconciled = normalize_reconciled_corporate_action_sources(
        nonempty, collected_at=collected_at, start_date=start_date,
        end_date=end_date, source_priority=source_priority,
    )
    previous_rows, previous_manifest_id = _load_latest_normalized_snapshot(catalog, root)
    snapshot = {row["action_id"]: row for row in previous_rows}
    changed_count = 0
    snapshot_conflicts = []
    for incoming in reconciled["canonical_records"]:
        prior = snapshot.get(incoming["action_id"])
        if prior is None:
            predecessors = _find_revision_predecessors(incoming, snapshot)
            if len(predecessors) == 1:
                prior = predecessors[0]
                incoming = {**incoming, "action_id": prior["action_id"]}
            elif len(predecessors) > 1:
                snapshot_conflicts.append({
                    "action_id": incoming["action_id"],
                    "status": "ambiguous_revision_identity",
                    "candidate_action_ids": sorted(
                        str(row.get("action_id") or "") for row in predecessors
                    ),
                    "incoming_sources": json.loads(incoming.get("source_ids_json") or "[]"),
                    "incoming_source_record_ids": json.loads(
                        incoming.get("source_record_ids_json") or "[]"
                    ),
                })
                continue
        if prior is not None:
            try:
                old_sources = set(json.loads(prior.get("source_ids_json") or "[]"))
                new_sources = set(json.loads(incoming.get("source_ids_json") or "[]"))
                old_record_ids = set(json.loads(prior.get("source_record_ids_json") or "[]"))
                new_record_ids = set(json.loads(incoming.get("source_record_ids_json") or "[]"))
            except (TypeError, ValueError, json.JSONDecodeError):
                old_sources, new_sources = set(), set()
                old_record_ids, new_record_ids = set(), set()
            # A newly introduced provider cannot silently overwrite a fact
            # previously established by a disjoint provider. Require both
            # sources in the same reconciliation batch to resolve that conflict.
            if old_sources and new_sources and old_sources.isdisjoint(new_sources):
                differing = [
                    field for field in (*_ECONOMIC_FIELDS, *_COMPARISON_DATE_FIELDS)
                    if prior.get(field) is not None and incoming.get(field) is not None
                    and not _same_canonical_value(field, prior[field], incoming[field])
                ]
                if differing:
                    snapshot_conflicts.append({
                        "action_id": incoming["action_id"],
                        "status": "conflict_with_existing_snapshot",
                        "previous_sources": sorted(old_sources),
                        "incoming_sources": sorted(new_sources),
                        "fields": differing,
                    })
                    continue
            # A missing value in a later source response cannot erase known facts.
            incoming = {**prior, **{k: v for k, v in incoming.items() if v is not None}}
            merged_sources = sorted(old_sources | new_sources)
            if merged_sources:
                incoming["source_ids_json"] = json.dumps(merged_sources, ensure_ascii=False)
                incoming["source_record_ids_json"] = json.dumps(
                    sorted(old_record_ids | new_record_ids), ensure_ascii=False
                )
                incoming["reconciliation_status"] = (
                    "multi_source_confirmed" if len(merged_sources) > 1
                    else incoming.get("reconciliation_status")
                )
            # The stored revision fingerprints the resulting canonical facts,
            # not merely the latest provider's partial observation.
            incoming["revision_id"] = _fingerprint({
                field: str(incoming.get(field))
                for field in (
                    "security_code", "ex_date", *_ECONOMIC_FIELDS,
                    *_COMPARISON_DATE_FIELDS,
                )
            })
        if (
            prior is None
            or prior.get("revision_id") != incoming.get("revision_id")
            or prior.get("source_ids_json") != incoming.get("source_ids_json")
            or prior.get("source_record_ids_json") != incoming.get("source_record_ids_json")
            or prior.get("reconciliation_status") != incoming.get("reconciliation_status")
        ):
            changed_count += 1
        snapshot[incoming["action_id"]] = incoming
    all_conflicts = reconciled["conflicts"] + snapshot_conflicts
    quarantine_manifest = quarantine_path = None
    if all_conflicts:
        quarantine_rows = []
        for conflict in all_conflicts:
            business_key = conflict.get("business_key")
            security_code = conflict.get("security_code")
            if security_code is None and isinstance(business_key, (list, tuple)) and business_key:
                security_code = str(business_key[0])
            source_ids = set(conflict.get("sources") or [])
            source_ids.update(conflict.get("previous_sources") or [])
            source_ids.update(conflict.get("incoming_sources") or [])
            quarantine_rows.append({
                "conflict_id": "cacq:" + _fingerprint({"run_id": run_id, "conflict": conflict}),
                "run_id": run_id,
                "security_code": security_code,
                "action_id": conflict.get("action_id"),
                "status": str(conflict.get("status") or "unclassified_conflict"),
                "source_ids_json": json.dumps(sorted(source_ids), ensure_ascii=False),
                "details_json": json.dumps(conflict, ensure_ascii=False, sort_keys=True, default=str),
                "collected_at": collected_at,
            })
        quarantine_table, quarantine_report = build_dataset_table(
            quarantine_rows, dataset_name="corporate_actions_quarantine",
            registry_path=registry, validator=validator,
            run_id=f"{run_id}-quarantine", max_rows=max_rows,
        )
        quarantine_manifest, quarantine_path = publish_dataset(
            quarantine_table, dataset_name="corporate_actions_quarantine",
            path=root / "quarantine" / "corporate_actions_quarantine" / f"{run_id}.parquet",
            data_root=root, manifest_root=manifest_root, catalog=catalog,
            source_id=None, run_id=f"{run_id}-quarantine",
            dataset_version=dataset_version, schema_registry_path=registry,
            code_version=code_version, quality_report=quarantine_report,
            parent_manifest_ids=tuple(item.manifest_id for item in raw_manifests),
            parameters={"quarantine_mode": "conflicts_and_ambiguous_observations",
                        "conflict_count": len(quarantine_rows)},
        )
    canonical_rows = list(snapshot.values())
    unchanged_count = len(reconciled["canonical_records"]) - changed_count
    normalized_manifest = normalized_path = None
    if canonical_rows and (changed_count or previous_manifest_id is None):
        normalized_run_id = f"{run_id}-normalized"
        table, report = build_dataset_table(
            canonical_rows, dataset_name="corporate_actions",
            registry_path=registry, validator=validator, run_id=normalized_run_id,
            max_rows=max_rows,
        )
        dates = [row["ex_date"] for row in canonical_rows if row.get("ex_date")]
        parents = [item.manifest_id for item in raw_manifests]
        if previous_manifest_id:
            parents.append(previous_manifest_id)
        normalized_manifest, normalized_path = publish_dataset(
            table, dataset_name="corporate_actions",
            path=root / "normalized" / "corporate_actions" / f"{run_id}.parquet",
            data_root=root, manifest_root=manifest_root, catalog=catalog,
            source_id=None, run_id=normalized_run_id,
            dataset_version=dataset_version, schema_registry_path=registry,
            code_version=code_version, quality_report=report,
            parent_manifest_ids=tuple(parents),
            min_date=min(dates) if dates else None,
            max_date=max(dates) if dates else None,
            parameters={
                "publication_mode": "multi_source_single_fact_snapshot",
                "source_count": len(nonempty),
                "source_observation_count": reconciled["source_observation_count"],
                "canonical_event_count": len(reconciled["canonical_records"]),
                "snapshot_row_count": len(canonical_rows),
                "changed_event_count": changed_count,
                "unchanged_event_count": unchanged_count,
                "conflict_count": len(reconciled["conflicts"]) + len(snapshot_conflicts),
                "unmatched_observations": reconciled["unmatched_observations"],
                "mapping_version": CORPORATE_ACTION_MAPPING_VERSION,
            },
        )
    return {
        "status": "canonical_published" if normalized_manifest else "raw_and_reconciliation_only",
        "raw": raw_results, "raw_manifests": raw_manifests,
        "normalized_manifest": normalized_manifest,
        "normalized_manifest_path": normalized_path,
        "quarantine_manifest": quarantine_manifest,
        "quarantine_manifest_path": quarantine_path,
        "quarantined_conflict_count": len(all_conflicts),
        "source_observation_count": reconciled["source_observation_count"],
        "canonical_event_count": len(reconciled["canonical_records"]),
        "published_event_count": len(reconciled["canonical_records"]) - len(snapshot_conflicts),
        "unchanged_event_count": unchanged_count,
        "duplicates_skipped": unchanged_count,
        "conflicts": all_conflicts,
        "unmatched_observations": reconciled["unmatched_observations"],
    }



def load_previous_closes_from_parquet(
    data_root: str | Path, actions: list[Mapping[str, Any]], *,
    parquet_paths: list[str | Path] | None = None,
    preferred_dataset: bool = False,
) -> dict[tuple[str, date], Decimal]:
    """Load each action's immediately preceding trading close from stock_daily Parquet."""
    import duckdb
    import pyarrow as pa
    from pathlib import Path

    root = Path(data_root) / "normalized" / "market" / "stock_daily"
    files = (
        [Path(item) for item in parquet_paths]
        if parquet_paths is not None
        else (sorted(root.rglob("*.parquet")) if root.exists() else [])
    )
    if not files:
        raise FileNotFoundError(f"no stock_daily Parquet files found under {root}")
    if any(not path.is_file() for path in files):
        raise FileNotFoundError("one or more selected daily-bar Parquet files do not exist")
    requested = sorted({
        (str(row["security_code"]), optional_date(row["ex_date"]))
        for row in actions if row.get("ex_date") is not None
    })
    if not requested:
        return {}
    requested_table = pa.Table.from_pylist([
        {"security_code": code, "ex_date": ex_date}
        for code, ex_date in requested
    ])
    connection = duckdb.connect(":memory:")
    try:
        connection.register("requested_actions", requested_table)
        parquet_paths = [str(path) for path in files]
        conflict_column = "MAX(bars.conflicts_json) AS conflicts_json" if preferred_dataset else "CAST(NULL AS VARCHAR) AS conflicts_json"
        rows = connection.execute(
            f"""
                WITH prior_dates AS (
                    SELECT requested.security_code, requested.ex_date,
                           MAX(bars.trade_date) AS prior_trade_date
                    FROM requested_actions AS requested
                    LEFT JOIN read_parquet(?, union_by_name = true) AS bars
                      ON bars.security_code = requested.security_code
                     AND bars.trade_date < requested.ex_date
                    GROUP BY requested.security_code, requested.ex_date
                )
                SELECT prior_dates.security_code, prior_dates.ex_date,
                       prior_dates.prior_trade_date,
                       COUNT(DISTINCT bars.close) AS distinct_close_count,
                       MIN(bars.close) AS min_close,
                       MAX(bars.close) AS max_close,
                       {conflict_column}
                FROM prior_dates
                LEFT JOIN read_parquet(?, union_by_name = true) AS bars
                  ON bars.security_code = prior_dates.security_code
                 AND bars.trade_date = prior_dates.prior_trade_date
                GROUP BY prior_dates.security_code, prior_dates.ex_date,
                         prior_dates.prior_trade_date
                """,
            [parquet_paths, parquet_paths],
        ).fetchall()
    finally:
        connection.close()
    missing = [
        (code, ex_date) for code, ex_date, prior_date, close_count, min_close, max_close, conflicts_json in rows
        if prior_date is None or min_close is None
    ]
    if missing:
        raise ValueError(f"previous trading close missing for corporate actions: {missing[:10]}")
    conflicts = [
        (code, ex_date, prior_date, str(min_close), str(max_close))
        for code, ex_date, prior_date, close_count, min_close, max_close, conflicts_json in rows
        if close_count > 1
    ]
    if conflicts:
        raise ValueError(
            "conflicting previous trading closes across stock_daily Parquet sources: "
            f"{conflicts[:10]}"
        )
    if preferred_dataset:
        close_conflicts = []
        for code, ex_date, prior_date, close_count, min_close, max_close, conflicts_json in rows:
            items = json.loads(conflicts_json or "[]")
            if any(item.get("field") == "close" for item in items):
                close_conflicts.append((code, ex_date, prior_date))
        if close_conflicts:
            raise ValueError(
                "preferred stock_daily has unresolved close conflicts for corporate actions: "
                f"{close_conflicts[:10]}"
            )
    return {
        (code, ex_date): Decimal(str(min_close))
        for code, ex_date, prior_date, close_count, min_close, max_close, conflicts_json in rows
    }

def publish_corporate_action_adjustment_factors(
    previous_closes: Mapping[tuple[str, date], Any] | None = None, *,
    collected_at: datetime, run_id: str, data_root: str,
    manifest_root: str, catalog: Any, schema_registry_path: str,
    quality_rules_path: str, code_version: str,
    dataset_version: str = "1.0.0",
    calculation_version: str = "1.0.0",
) -> dict[str, Any]:
    """Calculate and publish factors exclusively from the latest canonical snapshot.

    Previous closes are keyed by (security_code, ex_date) and must represent
    the last valid trading close before the ex-date. This function deliberately
    does not guess missing market prices or consume source-specific observations.
    """
    from pathlib import Path
    from .corporate_actions import calculate_adjustment_factors
    from .dataset_pipeline import build_dataset_table, publish_dataset
    from .quality.validator import QualityValidator

    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise ValueError("run_id must be a safe non-empty identifier")
    root = Path(data_root)
    canonical_rows, parent_manifest_id = _load_latest_normalized_snapshot(catalog, root)
    if parent_manifest_id is None:
        return {"status": "no_canonical_snapshot", "factor_count": 0,
                "manifest": None}
    effective_rows = [row for row in canonical_rows if row.get("ex_date") is not None]
    if not effective_rows:
        return {"status": "no_effective_actions", "factor_count": 0,
                "parent_manifest_id": parent_manifest_id, "manifest": None}
    previous_close_manifest_ids: list[str] = []
    previous_close_source = "caller_supplied" if previous_closes is not None else "catalog"
    if previous_closes is None:
        preferred_manifests = [
            item for item in catalog.list_manifests("stock_daily_preferred")
            if item["quality_status"] == "passed"
        ]
        if preferred_manifests:
            preferred_manifest = preferred_manifests[0]
            parquet_files = [
                root / item["file_path"]
                for item in catalog.list_files(preferred_manifest["manifest_id"])
                if item["file_path"].endswith(".parquet")
            ]
            if len(parquet_files) != 1:
                raise ValueError("latest stock_daily_preferred manifest must contain exactly one Parquet file")
            previous_closes = load_previous_closes_from_parquet(
                root, effective_rows, parquet_paths=parquet_files,
                preferred_dataset=True,
            )
            previous_close_manifest_ids = [preferred_manifest["manifest_id"]]
            previous_close_source = "stock_daily_preferred"
        else:
            stock_manifests = [
                item for item in catalog.list_manifests("stock_daily")
                if item["quality_status"] == "passed"
            ]
            parquet_files = []
            for stock_manifest in stock_manifests:
                parquet_files.extend([
                    root / item["file_path"]
                    for item in catalog.list_files(stock_manifest["manifest_id"])
                    if item["file_path"].endswith(".parquet")
                ])
            if not parquet_files:
                raise FileNotFoundError("no registered quality-passed stock_daily Parquet manifests found")
            previous_closes = load_previous_closes_from_parquet(
                root, effective_rows, parquet_paths=parquet_files,
            )
            previous_close_manifest_ids = [item["manifest_id"] for item in stock_manifests]
            previous_close_source = "stock_daily"
    factors = calculate_adjustment_factors(
        effective_rows, previous_closes=previous_closes,
        calculation_version=calculation_version,
    )
    # The registry stores DECIMAL(38, 10); quantize derived values explicitly
    # rather than letting Arrow reject or silently truncate higher precision.
    factor_quantum = Decimal("0.0000000001")
    factors = [{
        **row,
        "previous_close": Decimal(str(row["previous_close"])).quantize(factor_quantum),
        "theoretical_ex_price": Decimal(str(row["theoretical_ex_price"])).quantize(factor_quantum),
        "adjustment_factor": Decimal(str(row["adjustment_factor"])).quantize(factor_quantum),
    } for row in factors]
    if not factors:
        return {"status": "no_factors", "factor_count": 0,
                "parent_manifest_id": parent_manifest_id, "manifest": None}

    registry = Path(schema_registry_path)
    validator = QualityValidator(registry, quality_rules_path)
    table, report = build_dataset_table(
        factors, dataset_name="adjustment_factors", registry_path=registry,
        validator=validator, run_id=f"{run_id}-adjustment-factors",
    )

    # Derived factors are content-idempotent for the same canonical parent and
    # calculation inputs, even when an orchestration retry uses a new run_id.
    import pyarrow.parquet as pq
    expected_rows = sorted(
        json.dumps(row, sort_keys=True, default=str, separators=(",", ":"))
        for row in table.to_pylist()
    )
    for existing in catalog.list_manifests("adjustment_factors"):
        existing_lineage = set(catalog.lineage(existing["manifest_id"]))
        if (parent_manifest_id not in existing_lineage
                or not set(previous_close_manifest_ids).issubset(existing_lineage)):
            continue
        parquet_files = [
            item for item in catalog.list_files(existing["manifest_id"])
            if item["file_path"].endswith(".parquet")
        ]
        if len(parquet_files) != 1:
            continue
        existing_path = root / parquet_files[0]["file_path"]
        if not existing_path.is_file():
            continue
        existing_rows = sorted(
            json.dumps(row, sort_keys=True, default=str, separators=(",", ":"))
            for row in pq.read_table(existing_path).to_pylist()
        )
        if existing_rows == expected_rows:
            return {
                "status": "already_published",
                "factor_count": len(factors),
                "parent_manifest_id": parent_manifest_id,
                "manifest": None,
                "existing_manifest_id": existing["manifest_id"],
                "existing_path": str(existing_path),
            }
    dates = [row["ex_date"] for row in factors]
    manifest, path = publish_dataset(
        table, dataset_name="adjustment_factors",
        path=root / "derived" / "adjustment_factors" / f"{run_id}.parquet",
        data_root=root, manifest_root=manifest_root, catalog=catalog,
        source_id=None, run_id=f"{run_id}-adjustment-factors",
        dataset_version=dataset_version, schema_registry_path=registry,
        code_version=code_version, quality_report=report,
        parent_manifest_ids=tuple([parent_manifest_id, *previous_close_manifest_ids]),
        min_date=min(dates), max_date=max(dates),
        parameters={
            "input_dataset": "corporate_actions",
            "input_manifest_id": parent_manifest_id,
            "previous_close_source": previous_close_source,
            "previous_close_manifest_ids": previous_close_manifest_ids,
            "calculation_version": calculation_version,
            "factor_count": len(factors),
        },
    )
    return {
        "status": "adjustment_factors_published",
        "factor_count": len(factors),
        "parent_manifest_id": parent_manifest_id,
        "manifest": manifest,
        "path": path,
    }


def publish_corporate_action_batch(
    source: str,
    records: list[Mapping[str, Any]],
    *,
    collected_at: datetime,
    start_date: date,
    end_date: date,
    run_id: str,
    data_root: str,
    manifest_root: str,
    catalog: Any,
    schema_registry_path: str,
    quality_rules_path: str,
    code_version: str,
    dataset_version: str = "1.0.0",
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Compatibility wrapper; all publication goes through the single-fact publisher."""
    result = publish_reconciled_corporate_action_batch(
        {source: records}, collected_at=collected_at, start_date=start_date,
        end_date=end_date, run_id=run_id, data_root=data_root,
        manifest_root=manifest_root, catalog=catalog,
        schema_registry_path=schema_registry_path,
        quality_rules_path=quality_rules_path, code_version=code_version,
        dataset_version=dataset_version, max_rows=max_rows,
    )
    raw = result["raw"].get(source, {})
    unmapped_raw_row_count = 0
    if source == "tqcenter":
        # Preserve the legacy status contract: Type=1 is normalized, while
        # unsupported Type codes remain available in RAW and make publication
        # explicitly partial even when Type=1 rows were also published.
        unmapped_raw_row_count = len(records) - len(map_tqcenter_dividend_rows(records))
    status = (
        "raw_only_unmapped_tqcenter_types"
        if source == "tqcenter" and result["canonical_event_count"] == 0
        else "raw_and_normalized_partial_tqcenter_type1_only"
        if source == "tqcenter" and unmapped_raw_row_count > 0
        else "raw_published_no_new_normalized_rows"
        if result["normalized_manifest"] is None
        else "raw_and_normalized_published"
    )
    return {
        **result,
        "status": status,
        "raw_manifest": raw.get("manifest"),
        "raw_manifest_path": raw.get("path"),
        "unmapped_raw_row_count": unmapped_raw_row_count,
        "duplicates_skipped": result["duplicates_skipped"],
    }


def collect_and_publish_corporate_actions(
    source: str,
    security_codes: list[str] | tuple[str, ...],
    *,
    collected_at: datetime,
    start_date: date,
    end_date: date,
    run_id: str,
    publish_options: Mapping[str, Any],
    baostock_year_type: str = "operate",
    tq_get_divid_factors: Any = None,
) -> dict[str, Any]:
    """Run a source collector and publish one unified corporate-action batch.

    AKShare discovers per-security history; BaoStock is queried year by year;
    TQCenter uses an injected Windows API callable and an explicit date range.
    Full-history collection is local and caller-batched; this function imposes
    no CI-sized security or row limit.
    """
    from .collection.corporate_actions import (
        AKShareDividendHistoryCollector,
        BaoStockDividendYearCollector,
        TQCenterDividendCollector,
    )
    from .collection.protocol import CollectionRequest

    codes = tuple(security_codes)
    if not codes:
        raise ValueError("security_codes cannot be empty")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")

    records: list[dict[str, Any]] = []
    if source == "akshare":
        request = CollectionRequest(
            source_id="akshare", dataset_name="corporate_actions_raw",
            run_id=run_id, security_codes=codes,
        )
        records.extend(AKShareDividendHistoryCollector().collect(request))
    elif source == "baostock":
        if baostock_year_type not in {"operate", "report"}:
            raise ValueError("baostock_year_type must be operate or report")
        collector = BaoStockDividendYearCollector()
        for year in range(start_date.year, end_date.year + 1):
            request = CollectionRequest(
                source_id="baostock", dataset_name="corporate_actions_raw",
                run_id=run_id, security_codes=codes,
                parameters={"year": year, "year_type": baostock_year_type},
            )
            records.extend(collector.collect(request))
    elif source == "tqcenter":
        if tq_get_divid_factors is None:
            raise ValueError("TQCenter requires tq_get_divid_factors from the Windows client")
        request = CollectionRequest(
            source_id="tqcenter", dataset_name="corporate_actions_raw",
            run_id=run_id, start_date=start_date, end_date=end_date,
            security_codes=codes,
        )
        records.extend(TQCenterDividendCollector(tq_get_divid_factors).collect(request))
    else:
        raise ValueError(f"unsupported corporate-action source: {source}")

    if not records:
        return {
            "status": "no_source_rows",
            "source": source,
            "security_count": len(codes),
            "row_count": 0,
        }
    return publish_corporate_action_batch(
        source, records, collected_at=collected_at,
        start_date=start_date, end_date=end_date, run_id=run_id,
        **dict(publish_options),
    )
