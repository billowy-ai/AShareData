from datetime import date

from scripts.prepare_qlib_audit_inputs import lifecycle_intervals_from_events


def test_lifecycle_interval_projection_preserves_source_facts_without_inference():
    events = [
        {
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": "600000.SH", "event_id": "listing-1",
        },
        {
            "security_code": "600000.SH", "event_type": "last_trade",
            "event_date": date(2025, 1, 2), "source": "exchange",
            "source_record_id": "last-trade-1", "event_id": "last-1",
        },
        {
            "security_code": "600000.SH", "event_type": "delist",
            "event_date": date(2025, 2, 3), "source": "exchange",
            "source_record_id": "delist-1", "event_id": "delist-1",
        },
    ]
    rows = lifecycle_intervals_from_events(events)
    assert [row["lifecycle_type"] for row in rows] == ["delisting", "listing"]
    listing = next(row for row in rows if row["lifecycle_type"] == "listing")
    assert listing["valid_from"] == "1999-11-10"
    assert listing["valid_to"] is None
    assert listing["source_record_id"] == "600000.SH"
    assert next(row for row in rows if row["lifecycle_type"] == "delisting")["valid_from"] == "2025-02-03"


def test_lifecycle_interval_projection_rejects_invalid_security_codes():
    try:
        lifecycle_intervals_from_events([{
            "security_code": "600000", "event_type": "listing",
            "event_date": date(1999, 11, 10),
        }])
    except ValueError as exc:
        assert "security_code" in str(exc)
    else:
        raise AssertionError("invalid security code must be rejected")
