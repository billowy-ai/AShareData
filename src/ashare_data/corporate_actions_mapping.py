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

CORPORATE_ACTION_MAPPING_VERSION = "1.0.0"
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
    merged_fields = ("action_type", *_ECONOMIC_FIELDS, *_COMPARISON_DATE_FIELDS,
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
            distinct = {str(value) for value in values.values()}
            if len(distinct) > 1:
                field_conflicts.append({"field": field, "values": {
                    source: str(value) for source, value in values.items()
                }})
            elif values:
                merged[field] = next(iter(values.values()))
            else:
                merged[field] = None
        if field_conflicts:
            conflicts.append({"business_key": key, "status": "field_conflict",
                              "sources": sorted(by_source),
                              "conflicts": field_conflicts})
            continue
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


def _load_latest_normalized_snapshot(catalog: Any, data_root: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Load the latest canonical snapshot, not the union of historical snapshots."""
    from pathlib import Path
    import pyarrow.parquet as pq

    manifests = catalog.list_manifests("corporate_actions")
    if not manifests:
        return [], None
    latest = manifests[0]
    rows: list[dict[str, Any]] = []
    for file_record in catalog.list_files(latest["manifest_id"]):
        relative_path = Path(file_record["file_path"])
        if relative_path.suffix.lower() != ".parquet":
            continue
        path = data_root / relative_path
        if not path.is_file():
            raise FileNotFoundError(f"catalogued corporate-action Parquet file is missing: {path}")
        rows.extend(pq.read_table(path).to_pylist())
    return rows, latest["manifest_id"]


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
    """Publish provider rows to RAW first, then NORMALIZED when semantics are verified.

    The caller owns source-registry registration and collection scheduling. A
    TQCenter Type=1 dividend/distribution rows use the documented per-10-share
    mapping. Type=11 and Type=15 remain RAW-only pending semantic validation.
    """
    from pathlib import Path

    from .dataset_pipeline import build_dataset_table, publish_dataset
    from .quality.validator import QualityValidator

    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise ValueError("run_id must be a safe non-empty identifier")
    if not records:
        raise ValueError("cannot publish an empty corporate-action batch")

    registry = Path(schema_registry_path)
    validator = QualityValidator(registry, quality_rules_path)
    raw_run_id = f"{run_id}-raw"
    raw_rows = prepare_corporate_actions_raw_rows(
        source, records, collected_at=collected_at, batch_id=run_id
    )
    raw_table, raw_report = build_dataset_table(
        raw_rows, dataset_name="corporate_actions_raw",
        registry_path=registry, validator=validator, run_id=raw_run_id,
        max_rows=max_rows,
    )
    root = Path(data_root)
    raw_manifest, raw_manifest_path = publish_dataset(
        raw_table, dataset_name="corporate_actions_raw",
        path=root / "raw" / "corporate_actions_raw" / f"{run_id}.parquet",
        data_root=root, manifest_root=manifest_root, catalog=catalog,
        source_id=source, run_id=raw_run_id, dataset_version=dataset_version,
        schema_registry_path=registry, code_version=code_version,
        quality_report=raw_report,
        parameters={"source_mapping_status": "raw_preserved"},
    )

    normalized_rows = normalize_corporate_action_source_rows(
        source, records, collected_at=collected_at,
        start_date=start_date, end_date=end_date,
    )
    mapped_row_count = len(normalized_rows)
    existing_action_ids = _existing_normalized_action_ids(catalog, root)
    normalized_rows = [
        row for row in normalized_rows
        if row["action_id"] not in existing_action_ids
    ]
    duplicates_skipped = mapped_row_count - len(normalized_rows)
    if not normalized_rows:
        return {
            "status": ("raw_published_no_new_normalized_rows" if duplicates_skipped
                       else "raw_only_unmapped_tqcenter_types" if source == "tqcenter"
                       else "raw_published_no_normalized_rows"),
            "raw_manifest": raw_manifest,
            "raw_manifest_path": raw_manifest_path,
            "normalized_manifest": None,
            "normalized_manifest_path": None,
            "duplicates_skipped": duplicates_skipped,
            "unmapped_raw_row_count": len(records) - mapped_row_count,
        }

    normalized_run_id = f"{run_id}-normalized"
    normalized_table, normalized_report = build_dataset_table(
        normalized_rows, dataset_name="corporate_actions",
        registry_path=registry, validator=validator, run_id=normalized_run_id,
        max_rows=max_rows,
    )
    dates = [row["ex_date"] for row in normalized_rows if row.get("ex_date") is not None]
    normalized_manifest, normalized_manifest_path = publish_dataset(
        normalized_table, dataset_name="corporate_actions",
        path=root / "normalized" / "corporate_actions" / f"{run_id}.parquet",
        data_root=root, manifest_root=manifest_root, catalog=catalog,
        source_id=source, run_id=normalized_run_id, dataset_version=dataset_version,
        schema_registry_path=registry, code_version=code_version,
        quality_report=normalized_report,
        parent_manifest_ids=(raw_manifest.manifest_id,),
        min_date=min(dates) if dates else None,
        max_date=max(dates) if dates else None,
        parameters={
            "source_mapping_status": (
                "partial_type1_only" if source == "tqcenter" else "verified_mapping"
            ),
            "mapping_version": CORPORATE_ACTION_MAPPING_VERSION,
            "raw_row_count": len(records),
            "mapped_source_row_count": mapped_row_count,
            "normalized_row_count": len(normalized_rows),
            "duplicates_skipped": duplicates_skipped,
        },
    )
    return {
        "status": (
            "raw_and_normalized_partial_tqcenter_type1_only"
            if source == "tqcenter" else "raw_and_normalized_published"
        ),
        "raw_manifest": raw_manifest,
        "raw_manifest_path": raw_manifest_path,
        "normalized_manifest": normalized_manifest,
        "normalized_manifest_path": normalized_manifest_path,
        "unmapped_raw_row_count": len(records) - mapped_row_count,
        "duplicates_skipped": duplicates_skipped,
    }



def publish_reconciled_corporate_action_batch(
    source_records: Mapping[str, list[Mapping[str, Any]]],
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
    source_priority: Mapping[str, int] | None = None,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Persist source observations as RAW and publish one canonical fact set."""
    from pathlib import Path
    from .dataset_pipeline import build_dataset_table, publish_dataset
    from .quality.validator import QualityValidator

    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise ValueError("run_id must be a safe non-empty identifier")
    if not source_records or not any(source_records.values()):
        raise ValueError("source_records must contain at least one provider row")
    registry = Path(schema_registry_path)
    validator = QualityValidator(registry, quality_rules_path)
    root = Path(data_root)
    raw_manifests, raw_results = [], {}
    for source in sorted(source_records):
        records = list(source_records[source])
        if not records:
            continue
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

    reconciled = normalize_reconciled_corporate_action_sources(
        {key: list(value) for key, value in source_records.items() if value},
        collected_at=collected_at, start_date=start_date, end_date=end_date,
        source_priority=source_priority,
    )
    previous_rows, previous_manifest_id = _load_latest_normalized_snapshot(catalog, root)
    snapshot_by_id = {row["action_id"]: row for row in previous_rows}
    changed_count = 0
    for row in reconciled["canonical_records"]:
        prior = snapshot_by_id.get(row["action_id"])
        if prior is None or prior.get("revision_id") != row.get("revision_id"):
            changed_count += 1
        # Merge partial observations into the previous canonical fact. A null
        # from a newer source pull is not allowed to erase known canonical data.
        if prior is not None:
            row = {**prior, **{key: value for key, value in row.items() if value is not None}}
        snapshot_by_id[row["action_id"]] = row
    canonical_rows = list(snapshot_by_id.values())
    duplicate_count = len(reconciled["canonical_records"]) - changed_count
    normalized_manifest = normalized_path = None
    if canonical_rows and (changed_count or previous_manifest_id is None):
        normalized_run_id = f"{run_id}-normalized"
        normalized_table, normalized_report = build_dataset_table(
            canonical_rows, dataset_name="corporate_actions",
            registry_path=registry, validator=validator, run_id=normalized_run_id,
            max_rows=max_rows,
        )
        dates = [row["ex_date"] for row in canonical_rows if row.get("ex_date")]
        parents = [item.manifest_id for item in raw_manifests]
        if previous_manifest_id:
            parents.append(previous_manifest_id)
        normalized_manifest, normalized_path = publish_dataset(
            normalized_table, dataset_name="corporate_actions",
            path=root / "normalized" / "corporate_actions" / f"{run_id}.parquet",
            data_root=root, manifest_root=manifest_root, catalog=catalog,
            source_id=None, run_id=normalized_run_id,
            dataset_version=dataset_version, schema_registry_path=registry,
            code_version=code_version, quality_report=normalized_report,
            parent_manifest_ids=tuple(parents),
            min_date=min(dates) if dates else None,
            max_date=max(dates) if dates else None,
            parameters={
                "publication_mode": "multi_source_single_fact_snapshot",
                "source_count": reconciled["source_count"],
                "source_observation_count": reconciled["source_observation_count"],
                "canonical_event_count": len(reconciled["canonical_records"]),
                "snapshot_row_count": len(canonical_rows),
                "changed_event_count": changed_count,
                "unchanged_event_count": duplicate_count,
                "conflict_count": len(reconciled["conflicts"]),
                "unmatched_observations": reconciled["unmatched_observations"],
                "mapping_version": CORPORATE_ACTION_MAPPING_VERSION,
            },
        )
    return {
        "status": "canonical_published" if normalized_manifest else "raw_and_reconciliation_only",
        "raw": raw_results, "raw_manifests": raw_manifests,
        "normalized_manifest": normalized_manifest,
        "normalized_manifest_path": normalized_path,
        "source_observation_count": reconciled["source_observation_count"],
        "canonical_event_count": len(reconciled["canonical_records"]),
        "published_event_count": len(canonical_rows),
        "duplicates_skipped": duplicate_count,
        "conflicts": reconciled["conflicts"],
        "unmatched_observations": reconciled["unmatched_observations"],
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
