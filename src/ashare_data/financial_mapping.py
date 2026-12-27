"""Explicit field-map based TQCenter professional financial fact mapping."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timezone
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from .financial import normalize_financial_facts

_ALLOWED_STATEMENTS = {"income", "balance", "cashflow"}


def validate_financial_field_map(field_map: Mapping[str, Any], *, require_fn: bool = True) -> dict[str, Any]:
    if not isinstance(field_map, Mapping):
        raise TypeError("field_map must be a mapping")
    version = field_map.get("field_map_version")
    fields = field_map.get("fields")
    if not isinstance(version, str) or not version.strip() or "replace-" in version.lower():
        raise ValueError("field_map_version must be a reviewed non-placeholder version")
    if not isinstance(fields, Mapping) or not fields:
        raise ValueError("field_map.fields must be a non-empty mapping")
    normalized = {}
    identities = set()
    for raw_code, spec in fields.items():
        code = str(raw_code).strip().upper() if require_fn else str(raw_code).strip()
        if not code or (require_fn and (not code.startswith("FN") or not code[2:].isdigit())):
            raise ValueError(f"invalid financial field code: {raw_code!r}")
        if not isinstance(spec, Mapping):
            raise TypeError(f"field map entry {code} must be a mapping")
        metric = spec.get("metric_code")
        statement = spec.get("statement_type")
        unit = spec.get("unit")
        currency = spec.get("currency")
        scope = spec.get("consolidation_scope")
        if not isinstance(metric, str) or not metric.strip() or "replace_" in metric.lower():
            raise ValueError(f"field map entry {code} requires a reviewed metric_code")
        if statement not in _ALLOWED_STATEMENTS:
            raise ValueError(f"field map entry {code} has invalid statement_type")
        if not isinstance(unit, str) or not unit.strip() or "replace_" in unit.lower():
            raise ValueError(f"field map entry {code} requires a reviewed explicit unit")
        if not isinstance(currency, str) or not currency.strip() or "replace_" in currency.lower():
            raise ValueError(f"field map entry {code} requires reviewed currency or NONE")
        identity = (statement, metric, scope)
        if identity in identities:
            raise ValueError(f"duplicate financial metric mapping: {identity}")
        identities.add(identity)
        normalized[code] = {
            "metric_code": metric.strip(), "statement_type": statement,
            "unit": unit.strip(), "currency": currency.strip(),
            "consolidation_scope": scope,
        }
    return {"field_map_version": version.strip(), "fields": normalized}


def map_tqcenter_financial_rows(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], collected_at: datetime,
) -> list[dict[str, Any]]:
    """Expand provider rows into one canonical fact per FN field and revision."""
    mapping = validate_financial_field_map(field_map)
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    facts = []
    local_tz = ZoneInfo("Asia/Shanghai")
    for row_index, raw in enumerate(raw_rows):
        if not isinstance(raw, Mapping):
            raise TypeError(f"financial RAW row {row_index} must be a mapping")
        payload = raw.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError(f"financial RAW row {row_index} is missing source_payload")
        code = raw.get("security_code")
        report_period = raw.get("report_period")
        announcement_date = raw.get("announcement_date")
        if not isinstance(code, str) or not report_period or not announcement_date:
            raise ValueError(f"financial RAW row {row_index} is missing identity/date fields")
        requested = [str(item).upper() for item in raw.get("requested_fields", [])]
        if not requested:
            requested = sorted(key for key in payload if str(key).upper() in mapping["fields"])
        unknown = sorted(set(requested) - set(mapping["fields"]))
        if unknown:
            raise ValueError(f"financial fields are not present in explicit field map: {unknown}")
        missing = sorted(set(requested) - {str(key).upper() for key in payload})
        if missing:
            raise ValueError(f"financial RAW row omitted mapped fields: {missing}")
        period = str(report_period)
        announcement = str(announcement_date)
        available_at = datetime.combine(
            datetime.fromisoformat(announcement).date(), time(23, 59, 59), tzinfo=local_tz,
        ).astimezone(timezone.utc)
        if available_at > collected_at.astimezone(timezone.utc):
            raise ValueError("financial announcement date is later than collection time")
        for field_code in requested:
            spec = mapping["fields"][field_code]
            value = payload.get(field_code)
            identity = {
                "source": "tqcenter", "security_code": code, "report_period": period,
                "announcement_date": announcement, "field_code": field_code,
                "value": value,
            }
            digest = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False, default=str,
                separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            facts.append({
                "security_code": code, "report_period": period,
                "statement_type": spec["statement_type"],
                "metric_code": spec["metric_code"], "metric_value": value,
                "unit": spec["unit"], "currency": spec["currency"],
                "announcement_date": announcement, "available_at": available_at,
                "revision_id": digest, "consolidation_scope": spec["consolidation_scope"],
                "source_record_id": f"tqcenter-financial:{digest}",
            })
    if not facts:
        raise ValueError("TQCenter financial batch produced no mapped facts")
    periods = [datetime.fromisoformat(str(row["report_period"])).date() for row in facts]
    return normalize_financial_facts(
        facts, source="tqcenter", collected_at=collected_at,
        start_period=min(periods), end_period=max(periods),
        max_rows=max(1, len(facts)),
    )



def map_baostock_financial_rows(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], collected_at: datetime,
) -> list[dict[str, Any]]:
    """Expand BaoStock statement fields into the canonical financial-fact schema."""
    mapping = validate_financial_field_map(field_map, require_fn=False)
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    local_tz = ZoneInfo("Asia/Shanghai")
    facts = []
    for row_index, raw in enumerate(raw_rows):
        payload = raw.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError(f"BaoStock financial RAW row {row_index} is missing source_payload")
        code = raw.get("security_code")
        report_period = raw.get("report_period")
        announcement = raw.get("announcement_date")
        if not isinstance(code, str) or not report_period or not announcement:
            raise ValueError(f"BaoStock financial RAW row {row_index} is missing identity/date fields")
        requested = [str(item) for item in raw.get("requested_fields", [])]
        if not requested:
            requested = sorted(key for key in payload if key in mapping["fields"])
        unknown = sorted(set(requested) - set(mapping["fields"]))
        if unknown:
            raise ValueError(f"BaoStock fields are not present in explicit field map: {unknown}")
        missing = sorted(set(requested) - set(payload))
        if missing:
            raise ValueError(f"BaoStock RAW row omitted mapped fields: {missing}")
        period = str(report_period)
        announcement_text = str(announcement)
        available_at = datetime.combine(
            datetime.fromisoformat(announcement_text).date(), time(23, 59, 59), tzinfo=local_tz,
        ).astimezone(timezone.utc)
        if available_at > collected_at.astimezone(timezone.utc):
            raise ValueError("BaoStock financial announcement date is later than collection time")
        for field in requested:
            spec = mapping["fields"][field]
            value = payload.get(field)
            identity = {
                "source": "baostock", "security_code": code, "report_period": period,
                "announcement_date": announcement_text, "field_code": field,
                "value": value, "source_record_id": raw.get("source_record_id"),
            }
            digest = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False, default=str,
                separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            facts.append({
                "security_code": code, "report_period": period,
                "statement_type": spec["statement_type"],
                "metric_code": spec["metric_code"], "metric_value": value,
                "unit": spec["unit"], "currency": spec["currency"],
                "announcement_date": announcement_text, "available_at": available_at,
                "revision_id": digest, "consolidation_scope": spec["consolidation_scope"],
                "source_record_id": f"baostock-financial:{raw.get('source_record_id')}:{field}",
            })
    if not facts:
        raise ValueError("BaoStock financial batch produced no mapped facts")
    periods = [datetime.fromisoformat(str(row["report_period"])).date() for row in facts]
    return normalize_financial_facts(
        facts, source="baostock", collected_at=collected_at,
        start_period=min(periods), end_period=max(periods),
        max_rows=max(1, len(facts)),
    )



def map_akshare_financial_rows(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], collected_at: datetime,
) -> list[dict[str, Any]]:
    """Expand AKShare/Sina statement columns into canonical PIT financial facts."""
    mapping = validate_financial_field_map(field_map, require_fn=False)
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    local_tz = ZoneInfo("Asia/Shanghai")
    facts = []
    for row_index, raw in enumerate(raw_rows):
        payload = raw.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError(f"AKShare financial RAW row {row_index} is missing source_payload")
        code = raw.get("security_code")
        report_period = raw.get("report_period")
        announcement = raw.get("announcement_date")
        if not isinstance(code, str) or not report_period or not announcement:
            raise ValueError(f"AKShare financial RAW row {row_index} is missing identity/date fields")
        requested = [str(item) for item in raw.get("requested_fields", [])]
        if not requested:
            requested = sorted(key for key in payload if key in mapping["fields"])
        unknown = sorted(set(requested) - set(mapping["fields"]))
        if unknown:
            raise ValueError(f"AKShare fields are not present in explicit field map: {unknown}")
        missing = sorted(set(requested) - set(payload))
        if missing:
            raise ValueError(f"AKShare RAW row omitted mapped fields: {missing}")
        period = str(report_period)
        announcement_text = str(announcement)
        available_at = datetime.combine(
            datetime.fromisoformat(announcement_text).date(), time(23, 59, 59), tzinfo=local_tz,
        ).astimezone(timezone.utc)
        if available_at > collected_at.astimezone(timezone.utc):
            raise ValueError("AKShare financial announcement date is later than collection time")
        for field in requested:
            spec = mapping["fields"][field]
            value = payload.get(field)
            identity = {
                "source": "akshare", "security_code": code, "report_period": period,
                "announcement_date": announcement_text, "field_code": field,
                "value": value, "source_record_id": raw.get("source_record_id"),
            }
            digest = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False, default=str,
                separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            facts.append({
                "security_code": code, "report_period": period,
                "statement_type": spec["statement_type"],
                "metric_code": spec["metric_code"], "metric_value": value,
                "unit": spec["unit"], "currency": spec["currency"],
                "announcement_date": announcement_text, "available_at": available_at,
                "revision_id": digest, "consolidation_scope": spec["consolidation_scope"],
                "source_record_id": f"akshare-financial:{raw.get('source_record_id')}:{field}",
            })
    if not facts:
        raise ValueError("AKShare financial batch produced no mapped facts")
    periods = [datetime.fromisoformat(str(row["report_period"])).date() for row in facts]
    return normalize_financial_facts(
        facts, source="akshare", collected_at=collected_at,
        start_period=min(periods), end_period=max(periods),
        max_rows=max(1, len(facts)),
    )
