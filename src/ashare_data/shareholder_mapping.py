"""Explicit field-map normalization for TQCenter GPJY activity observations."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from .security_master import optional_date


def validate_gpjy_field_map(field_map: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(field_map, Mapping):
        raise TypeError("field_map must be a mapping")
    version, fields = field_map.get("field_map_version"), field_map.get("fields")
    if not isinstance(version, str) or not version.strip() or "replace-" in version.lower():
        raise ValueError("field_map_version must be a reviewed non-placeholder version")
    if not isinstance(fields, Mapping) or not fields:
        raise ValueError("field_map.fields must be a non-empty mapping")
    result = {}
    identities = set()
    for raw_code, raw_spec in fields.items():
        code = str(raw_code).strip().upper()
        if not code.startswith("GP") or not code[2:].isdigit():
            raise ValueError(f"invalid GPJY field code: {raw_code!r}")
        if not isinstance(raw_spec, Mapping) or not isinstance(raw_spec.get("components"), list):
            raise ValueError(f"{code} requires a components list")
        components = []
        for component in raw_spec["components"]:
            if not isinstance(component, Mapping):
                raise TypeError(f"{code} components must be mappings")
            index = component.get("value_index")
            metric = component.get("metric_code")
            unit = component.get("unit")
            multiplier = component.get("multiplier")
            if isinstance(index, bool) or not isinstance(index, int) or index < 0:
                raise ValueError(f"{code} value_index must be a non-negative integer")
            if not isinstance(metric, str) or not metric.strip():
                raise ValueError(f"{code} metric_code is required")
            if not isinstance(unit, str) or not unit.strip():
                raise ValueError(f"{code} unit is required")
            try:
                factor = Decimal(str(multiplier))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError(f"{code} multiplier must be numeric") from exc
            if not factor.is_finite() or factor == 0:
                raise ValueError(f"{code} multiplier must be finite and non-zero")
            identity = metric.strip()
            if identity in identities:
                raise ValueError(f"duplicate GPJY metric mapping: {identity}")
            identities.add(identity)
            components.append({
                "value_index": index, "metric_code": metric.strip(),
                "unit": unit.strip(), "multiplier": factor,
            })
        if not components:
            raise ValueError(f"{code} must map at least one component")
        result[code] = {"components": components}
    return {"field_map_version": version.strip(), "fields": result}


def map_tqcenter_gpjy_rows(
    raw_rows: Sequence[Mapping[str, Any]], *,
    field_map: Mapping[str, Any], collected_at: datetime,
) -> list[dict[str, Any]]:
    mapping = validate_gpjy_field_map(field_map)
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    facts = []
    seen = set()
    local_tz = ZoneInfo("Asia/Shanghai")
    for row_index, raw in enumerate(raw_rows):
        code, field = raw.get("security_code"), str(raw.get("source_field", "")).upper()
        if not isinstance(code, str) or field not in mapping["fields"]:
            raise ValueError(f"GPJY RAW row {row_index} has no mapped security/source_field")
        day = optional_date(raw.get("observation_date"))
        if day is None:
            raise ValueError(f"GPJY RAW row {row_index} has invalid observation_date")
        values = raw.get("raw_values")
        if not isinstance(values, list):
            raise ValueError(f"GPJY RAW row {row_index} requires raw_values")
        available_at = datetime.combine(day, time(23, 59, 59), tzinfo=local_tz).astimezone(timezone.utc)
        if available_at > collected_at.astimezone(timezone.utc):
            raise ValueError(f"GPJY observation date is later than collection time: {day}")
        for component in mapping["fields"][field]["components"]:
            index = component["value_index"]
            if index >= len(values):
                raise ValueError(f"{field} RAW value array is missing component index {index}")
            raw_value = values[index]
            try:
                value = None if raw_value is None or str(raw_value).strip() in {"", "--", "nan", "None"} else Decimal(str(raw_value)) * component["multiplier"]
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"{field} component {index} is not numeric") from exc
            if value is not None and not value.is_finite():
                raise ValueError(f"{field} component {index} must be finite")
            identity = {
                "security_code": code, "observation_date": day.isoformat(),
                "source_field": field, "value_index": index,
                "metric_code": component["metric_code"],
                "metric_value": str(value) if value is not None else None,
            }
            digest = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            key = (code, day, component["metric_code"], field)
            if key in seen:
                raise ValueError(f"duplicate GPJY normalized metric: {key}")
            seen.add(key)
            facts.append({
                "security_code": code, "observation_date": day, "announcement_date": None,
                "metric_code": component["metric_code"], "metric_value": value,
                "unit": component["unit"], "source": "tqcenter",
                "source_field": field,
                "source_record_id": f"tqcenter-gpjy:{code}:{day.isoformat()}:{field}:{index}",
                "revision_id": digest, "available_at": available_at,
                "collected_at": collected_at.astimezone(timezone.utc),
            })
    if not facts:
        raise ValueError("GPJY mapping produced no normalized facts")
    return sorted(facts, key=lambda row: (
        row["security_code"], row["observation_date"], row["metric_code"],
    ))



def normalize_akshare_shareholder_count_rows(
    raw_rows: Sequence[Mapping[str, Any]], *, collected_at: datetime,
) -> list[dict[str, Any]]:
    """Normalize AKShare shareholder-count history with announcement-time PIT."""
    from decimal import Decimal, InvalidOperation

    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    local_tz = ZoneInfo("Asia/Shanghai")
    output = []
    seen = set()
    for index, raw in enumerate(raw_rows):
        code = raw.get("security_code")
        observation = optional_date(raw.get("observation_date"))
        announcement = optional_date(raw.get("announcement_date"))
        if not isinstance(code, str) or observation is None or announcement is None:
            raise ValueError(f"AKShare shareholder-count row {index} is missing identity/date")
        try:
            value = Decimal(str(raw.get("shareholder_count")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("shareholder_count must be numeric") from exc
        if not value.is_finite() or value < 0 or value != value.to_integral_value():
            raise ValueError("shareholder_count must be a finite non-negative integer")
        source_record_id = str(raw.get("source_record_id", "")).strip()
        if not source_record_id:
            raise ValueError("AKShare shareholder-count source_record_id is required")
        key = (code, observation, source_record_id)
        if key in seen:
            raise ValueError(f"duplicate AKShare shareholder-count record: {key}")
        seen.add(key)
        available_at = datetime.combine(
            announcement, time(23, 59, 59), tzinfo=local_tz,
        ).astimezone(timezone.utc)
        if available_at > collected_at.astimezone(timezone.utc):
            raise ValueError("AKShare shareholder announcement date is later than collection time")
        identity = {
            "security_code": code, "observation_date": observation.isoformat(),
            "announcement_date": announcement.isoformat(), "shareholder_count": str(value),
            "source_record_id": source_record_id,
        }
        digest = hashlib.sha256(json.dumps(
            identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        output.append({
            "security_code": code, "observation_date": observation,
            "announcement_date": announcement, "metric_code": "shareholder_count",
            "metric_value": value, "unit": "count", "source": "akshare",
            "source_field": "stock_zh_a_gdhs_detail_em:股东户数-本次",
            "source_record_id": source_record_id, "revision_id": digest,
            "available_at": available_at,
            "collected_at": collected_at.astimezone(timezone.utc),
        })
    if not output:
        raise ValueError("AKShare shareholder-count response is empty")
    return sorted(output, key=lambda row: (row["security_code"], row["observation_date"]))
