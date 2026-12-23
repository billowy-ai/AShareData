import pytest

from ashare_data.security_event_execution import (
    security_event_plan_fingerprint,
    validate_security_event_checkpoint,
)
from ashare_data.security_event_planning import plan_cninfo_announcement_queries


def test_security_event_checkpoint_resumes_only_same_plan():
    plan = plan_cninfo_announcement_queries(
        ["600000.SH"], __import__("datetime").date(2026, 1, 1),
        __import__("datetime").date(2026, 1, 2), categories=["风险提示"],
    )
    fingerprint = security_event_plan_fingerprint(plan)
    request_ids = [item["request_id"] for item in plan["requests"]]
    checkpoint = {
        "version": 1, "plan_fingerprint": fingerprint,
        "completed_request_ids": [request_ids[0]], "failed_request": None,
    }

    assert validate_security_event_checkpoint(
        checkpoint, fingerprint=fingerprint, request_ids=request_ids,
    )["completed_request_ids"] == [request_ids[0]]
    with pytest.raises(ValueError, match="fingerprint"):
        validate_security_event_checkpoint(
            checkpoint, fingerprint="changed", request_ids=request_ids,
        )


def test_security_event_checkpoint_rejects_unknown_duplicate_and_completed_failed_ids():
    plan = plan_cninfo_announcement_queries(
        ["600000.SH"], __import__("datetime").date(2026, 1, 1),
        __import__("datetime").date(2026, 1, 2), categories=["风险提示"],
    )
    fingerprint = security_event_plan_fingerprint(plan)
    request_id = plan["requests"][0]["request_id"]
    request_ids = [request_id]
    checkpoint = {
        "version": 1, "plan_fingerprint": fingerprint,
        "completed_request_ids": [request_id, request_id], "failed_request": None,
    }
    with pytest.raises(ValueError, match="unique"):
        validate_security_event_checkpoint(
            checkpoint, fingerprint=fingerprint, request_ids=request_ids,
        )
    checkpoint["completed_request_ids"] = []
    checkpoint["failed_request"] = {"request_id": "not-in-plan", "error": "failed"}
    with pytest.raises(ValueError, match="invalid"):
        validate_security_event_checkpoint(
            checkpoint, fingerprint=fingerprint, request_ids=request_ids,
        )
    checkpoint["failed_request"] = {"request_id": request_id, "error": "failed"}
    checkpoint["completed_request_ids"] = [request_id]
    with pytest.raises(ValueError, match="already completed"):
        validate_security_event_checkpoint(
            checkpoint, fingerprint=fingerprint, request_ids=request_ids,
        )
