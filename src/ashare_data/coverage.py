"""Explicit coverage benchmark definitions; denominators are never guessed."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REQUIRED_FIELDS = {
    "dataset_name", "unit", "scope_fields", "denominator_rule",
    "numerator_rule", "exclusions", "rt_ids",
}


def load_coverage_benchmarks(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("version") != "1.0.0" or not isinstance(payload.get("benchmarks"), list):
        raise ValueError("coverage benchmark file must have version 1.0.0 and a benchmarks list")
    seen: set[str] = set()
    for index, item in enumerate(payload["benchmarks"]):
        missing = REQUIRED_FIELDS - set(item)
        if missing:
            raise ValueError(f"benchmark {index} missing fields: {sorted(missing)}")
        name = item["dataset_name"]
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError(f"benchmark {index} has an empty or duplicate dataset_name")
        seen.add(name)
        if not isinstance(item["scope_fields"], list) or not item["scope_fields"]:
            raise ValueError(f"benchmark {name} requires scope_fields")
        if not isinstance(item["rt_ids"], list) or any(
            not isinstance(test_id, str) or not test_id.startswith("RT-") for test_id in item["rt_ids"]
        ):
            raise ValueError(f"benchmark {name} has invalid RT references")
    return payload


def build_coverage_scope_key(benchmark: dict[str, Any], values: dict[str, Any]) -> str:
    """Build a deterministic scope key from exactly the declared dimensions."""
    fields = benchmark["scope_fields"]
    missing = [field for field in fields if values.get(field) is None or str(values[field]).strip() == ""]
    extra = sorted(set(values) - set(fields))
    if missing or extra:
        raise ValueError(f"scope values mismatch; missing={missing}, extra={extra}")
    return "|".join(f"{field}={str(values[field]).strip()}" for field in fields)



def _timestamp(value: Any, field: str):
    from datetime import datetime

    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def register_coverage_evidence(
    catalog: Any,
    payload: dict[str, Any],
    definitions: dict[str, Any],
) -> dict[str, int]:
    """Register measured coverage only when both denominator and numerator provenance are supplied."""
    benchmarks = {item["dataset_name"]: item for item in definitions["benchmarks"]}
    from datetime import date

    target_ids: dict[tuple[str, str], str] = {}
    expected_counts: dict[tuple[str, str], int] = {}
    for target in payload.get("targets", []):
        dataset = target.get("dataset_name")
        if dataset not in benchmarks:
            raise ValueError(f"no coverage benchmark registered for dataset: {dataset}")
        benchmark = benchmarks[dataset]
        scope_key = build_coverage_scope_key(benchmark, target.get("scope", {}))
        key = (dataset, scope_key)
        if key in target_ids:
            raise ValueError(f"duplicate coverage target: {dataset}/{scope_key}")
        evidence = target.get("denominator_evidence")
        if not isinstance(evidence, dict) or not all(
            isinstance(evidence.get(key), str) and evidence[key].strip()
            for key in ("reference", "method")
        ):
            raise ValueError(f"{dataset}/{scope_key} requires denominator reference and method")
        measured_at = _timestamp(evidence.get("measured_at"), "denominator_evidence.measured_at")
        start_date = date.fromisoformat(target["start_date"]) if target.get("start_date") else None
        end_date = date.fromisoformat(target["end_date"]) if target.get("end_date") else None
        target_id = catalog.register_health_coverage_target(
            dataset_name=dataset, scope_key=scope_key, expected_count=target.get("expected_count"),
            start_date=start_date, end_date=end_date,
            description=target.get("description", ""),
            denominator_evidence={**evidence, "measured_at": measured_at.isoformat()},
        )
        target_ids[(dataset, scope_key)] = target_id
        expected_counts[(dataset, scope_key)] = target["expected_count"]

    observation_count = 0
    for observation in payload.get("observations", []):
        dataset = observation.get("dataset_name")
        if dataset not in benchmarks:
            raise ValueError(f"no coverage benchmark registered for dataset: {dataset}")
        scope_key = build_coverage_scope_key(benchmarks[dataset], observation.get("scope", {}))
        target_id = target_ids.get((dataset, scope_key))
        if target_id is None:
            raise ValueError(f"observation has no matching target: {dataset}/{scope_key}")
        evidence = observation.get("evidence")
        if not isinstance(evidence, dict) or not all(
            isinstance(evidence.get(key), str) and evidence[key].strip()
            for key in ("reference", "method")
        ):
            raise ValueError(f"{dataset}/{scope_key} requires observation reference and method")
        observed_count = observation.get("observed_count")
        if isinstance(observed_count, bool) or not isinstance(observed_count, int) or observed_count < 0:
            raise ValueError("observed_count must be a non-negative integer")
        if observed_count > expected_counts[(dataset, scope_key)]:
            raise ValueError(f"observed_count exceeds expected_count for {dataset}/{scope_key}")
        measured_at = _timestamp(observation.get("measured_at"), "observation.measured_at")
        catalog.record_health_coverage(
            target_id=target_id, observed_count=observed_count,
            measured_at=measured_at, evidence={**evidence, "scope_key": scope_key},
        )
        observation_count += 1
    return {"target_count": len(target_ids), "observation_count": observation_count}
