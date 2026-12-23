from datetime import date, datetime, timezone

import pytest

from ashare_data.security_event_audit import audit_security_event_history


def event(event_id, event_type, effective_date, **extra):
    return {
        "event_id": event_id,
        "security_code": "600000.SH",
        "event_type": event_type,
        "announcement_date": date(2026, 1, 2),
        "announced_at": datetime(2026, 1, 2, 1, tzinfo=timezone.utc),
        "effective_date": effective_date,
        "end_date": None,
        "event_subtype": None,
        "source_record_id": f"cninfo:{event_id}",
        **extra,
    }


def test_audit_builds_half_open_intervals_from_explicit_transitions():
    rows = [
        event("a", "risk_warning_applied", date(2026, 1, 5), event_subtype="ST"),
        event("b", "risk_warning_changed", date(2026, 4, 1), event_subtype="*ST"),
        event("c", "risk_warning_removed", date(2026, 8, 1)),
    ]
    report = audit_security_event_history(rows)

    assert report["status"] == "structurally_consistent"
    assert report["coverage_complete"] is False
    assert report["risk_warning_intervals"] == [
        {
            "security_code": "600000.SH", "state": "ST",
            "valid_from": date(2026, 1, 5), "valid_to": date(2026, 4, 1),
            "source_event_ids": ["a"], "temporal_precision": "effective_interval",
            "initial_state_before_valid_from": "unknown",
            "interval_end_basis": "next_transition",
        },
        {
            "security_code": "600000.SH", "state": "*ST",
            "valid_from": date(2026, 4, 1), "valid_to": date(2026, 8, 1),
            "source_event_ids": ["b"], "temporal_precision": "effective_interval",
            "initial_state_before_valid_from": "unknown",
            "interval_end_basis": "next_transition",
        },
        {
            "security_code": "600000.SH", "state": "none",
            "valid_from": date(2026, 8, 1), "valid_to": None,
            "source_event_ids": ["c"], "temporal_precision": "effective_interval",
            "initial_state_before_valid_from": "unknown",
            "interval_end_basis": "open_ended_until_new_evidence",
        },
    ]


def test_audit_does_not_resolve_conflicting_same_day_transitions():
    rows = [
        event("a", "risk_warning_applied", date(2026, 1, 5), event_subtype="ST"),
        event("b", "risk_warning_removed", date(2026, 1, 5)),
    ]
    report = audit_security_event_history(rows)

    assert report["status"] == "review_required"
    assert report["error_count"] == 1
    assert report["risk_warning_interval_count"] == 0
    assert report["issues"][0]["code"] == "ambiguous_risk_transition"


def test_audit_marks_missing_effective_date_and_provenance_without_inference():
    row = event("a", "risk_warning_applied", None, source_record_id=None)
    report = audit_security_event_history([row])

    assert report["status"] == "review_required"
    assert {item["code"] for item in report["issues"]} == {
        "risk_event_missing_effective_date", "missing_source_record_id",
    }
    assert report["risk_warning_interval_count"] == 0


def test_expected_security_without_events_is_unknown_not_no_event():
    report = audit_security_event_history([], expected_security_codes=["600000.SH"])

    assert report["unobserved_expected_security_codes"] == ["600000.SH"]
    assert report["coverage_complete"] is False
    assert "does not prove no historical events" in report["issues"][0]["meaning"]


def test_duplicate_event_ids_are_reported():
    row = event("a", "risk_warning_applied", date(2026, 1, 5), event_subtype="ST")
    report = audit_security_event_history([row, row])

    assert report["error_count"] == 1
    assert report["issues"][0]["code"] == "duplicate_event_id"


def test_audit_rejects_naive_announcement_timestamps():
    row = event("a", "risk_warning_applied", date(2026, 1, 5))
    row["announced_at"] = datetime(2026, 1, 2)

    with pytest.raises(ValueError, match="timezone-aware"):
        audit_security_event_history([row])



def test_ambiguous_transition_cuts_prior_interval_and_does_not_bridge_unknown_gap():
    rows = [
        event("a", "risk_warning_applied", date(2026, 1, 5), event_subtype="ST"),
        event("b", "risk_warning_applied", date(2026, 3, 1), event_subtype="ST"),
        event("c", "risk_warning_removed", date(2026, 3, 1)),
        event("d", "risk_warning_applied", date(2026, 5, 1), event_subtype="*ST"),
    ]
    report = audit_security_event_history(rows)

    assert report["error_count"] == 1
    assert report["risk_warning_intervals"] == [
        {
            "security_code": "600000.SH", "state": "ST",
            "valid_from": date(2026, 1, 5), "valid_to": date(2026, 3, 1),
            "source_event_ids": ["a"], "temporal_precision": "effective_interval",
            "initial_state_before_valid_from": "unknown",
            "interval_end_basis": "next_transition",
        },
        {
            "security_code": "600000.SH", "state": "*ST",
            "valid_from": date(2026, 5, 1), "valid_to": None,
            "source_event_ids": ["d"], "temporal_precision": "effective_interval",
            "initial_state_before_valid_from": "unknown",
            "interval_end_basis": "open_ended_until_new_evidence",
        },
    ]


def test_explicit_end_date_closes_known_interval_without_inventing_following_state():
    rows = [
        event("a", "risk_warning_applied", date(2026, 1, 5),
              event_subtype="ST", end_date=date(2026, 2, 1)),
        event("b", "risk_warning_changed", date(2026, 3, 1), event_subtype="*ST"),
    ]
    report = audit_security_event_history(rows)

    assert report["risk_warning_intervals"][0]["valid_to"] == date(2026, 2, 1)
    assert report["risk_warning_intervals"][0]["interval_end_basis"] == "explicit_end_date_and_next_transition"



def test_invalid_explicit_end_date_is_not_emitted_as_a_valid_timeline_interval():
    rows = [
        event("bad", "risk_warning_applied", date(2026, 1, 5),
              event_subtype="ST", end_date=date(2026, 1, 4)),
    ]
    report = audit_security_event_history(rows)

    assert report["error_count"] == 1
    assert report["risk_warning_interval_count"] == 0
    assert report["issues"][0]["code"] == "invalid_effective_interval"
