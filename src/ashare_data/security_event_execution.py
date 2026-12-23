"""Checkpoint identity helpers for CNINFO announcement-plan execution."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


def security_event_plan_fingerprint(plan: Mapping[str, Any]) -> str:
    canonical = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_security_event_checkpoint(
    checkpoint: Mapping[str, Any], *, fingerprint: str, request_ids: list[str],
) -> dict[str, Any]:
    if not isinstance(checkpoint, Mapping) or checkpoint.get("version") != 1:
        raise ValueError("unsupported security-event checkpoint version")
    if checkpoint.get("plan_fingerprint") != fingerprint:
        raise ValueError("security-event checkpoint plan fingerprint mismatch")
    completed = checkpoint.get("completed_request_ids")
    if (
        not isinstance(completed, list)
        or any(not isinstance(item, str) for item in completed)
        or len(set(completed)) != len(completed)
    ):
        raise ValueError("security-event checkpoint completed IDs must be unique strings")
    allowed = set(request_ids)
    if any(not isinstance(item, str) or item not in allowed for item in completed):
        raise ValueError("security-event checkpoint contains request outside plan")
    failed = checkpoint.get("failed_request")
    if failed is not None:
        if not isinstance(failed, Mapping):
            raise ValueError("security-event failed_request must be an object or null")
        request_id = failed.get("request_id")
        if not isinstance(request_id, str) or request_id not in allowed or request_id in completed:
            raise ValueError("security-event failed request is invalid or already completed")
        if not isinstance(failed.get("error"), str) or not failed["error"]:
            raise ValueError("security-event failed request requires error")
    return dict(checkpoint)
