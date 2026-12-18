"""Import bounded real-data validation evidence references without changing RT statuses."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

LEVEL_STATUSES = {"passed", "partial", "failed", "not_tested", "environment_limited", "not_applicable"}
COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
SENSITIVE_KEYS = {"token", "password", "secret", "api_key", "authorization"}


def _contains_sensitive_key(value: Any) -> bool:
    if isinstance(value, dict):
        return any(str(key).lower() in SENSITIVE_KEYS or _contains_sensitive_key(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_sensitive_key(item) for item in value)
    return False


def register_validation_evidence(
    catalog: Any, payload: dict[str, Any], ledger: dict[str, Any],
) -> dict[str, int]:
    """Validate and persist evidence packages for known RT IDs; never mutate ledger statuses."""
    known_ids = {item["test_id"] for item in ledger["items"]}
    records = payload.get("evidence_records")
    if not isinstance(records, list) or not records:
        raise ValueError("payload requires a non-empty evidence_records list")
    registered = 0
    for index, record in enumerate(records):
        test_id = record.get("test_id")
        if test_id not in known_ids:
            raise ValueError(f"unknown RT test_id at evidence_records[{index}]: {test_id}")
        tested_at_value = record.get("tested_at")
        if not isinstance(tested_at_value, str):
            raise ValueError(f"{test_id} tested_at must be ISO-8601")
        try:
            tested_at = datetime.fromisoformat(tested_at_value)
        except ValueError as exc:
            raise ValueError(f"{test_id} tested_at must be ISO-8601") from exc
        if tested_at.tzinfo is None or tested_at.utcoffset() is None:
            raise ValueError(f"{test_id} tested_at must include a timezone")
        scope = record.get("scope")
        if not isinstance(scope, dict):
            raise ValueError(f"{test_id} requires an explicit bounded scope")
        limits = [scope.get(key) for key in ("max_rows", "max_requests", "max_items")
                  if key in scope]
        if not limits or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
                             for value in limits):
            raise ValueError(f"{test_id} requires an explicit bounded scope with positive integer limits")
        levels = record.get("levels")
        if not isinstance(levels, dict) or not levels:
            raise ValueError(f"{test_id} requires level results")
        if any(key not in {"L1", "L2", "L3", "L4"} or value not in LEVEL_STATUSES
               for key, value in levels.items()):
            raise ValueError(f"{test_id} contains an invalid L1-L4 result")
        evidence = record.get("evidence")
        if (not isinstance(evidence, dict) or not evidence.get("report") or
                not any(evidence.get(key) for key in ("raw", "manifest_id", "run_id"))):
            raise ValueError(f"{test_id} requires report and raw/manifest_id/run_id references")
        if _contains_sensitive_key(record):
            raise ValueError(f"{test_id} evidence must not contain credential fields")
        provider, api = record.get("provider"), record.get("api")
        branch, commit_sha = record.get("branch"), record.get("commit")
        if not all(isinstance(value, str) and value.strip()
                   for value in (provider, api, branch, commit_sha)):
            raise ValueError(f"{test_id} requires provider, api, branch and commit")
        if not COMMIT_SHA.fullmatch(commit_sha):
            raise ValueError(f"{test_id} commit must be a hexadecimal Git SHA")
        catalog.record_real_data_validation_evidence(
            test_id=test_id, tested_at=tested_at, provider=provider, api=api,
            branch=branch, commit_sha=commit_sha, scope=scope, levels=levels,
            evidence=evidence, provider_version=record.get("provider_version"),
            issues=record.get("issues", []), notes=record.get("notes", ""),
        )
        registered += 1
    return {"registered_evidence_count": registered, "ledger_item_count": len(known_ids)}
