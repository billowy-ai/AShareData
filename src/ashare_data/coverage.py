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
