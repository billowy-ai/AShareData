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
    assert listing["valid_to"] == "2025-02-03"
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



def test_lifecycle_projection_does_not_choose_between_conflicting_terminal_dates():
    events = [
        {
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": "tq-1", "event_id": "listing-1",
        },
        {
            "security_code": "600000.SH", "event_type": "delisting",
            "event_date": date(2025, 2, 3), "source": "exchange-a",
            "source_record_id": "a-1", "event_id": "delist-a",
        },
        {
            "security_code": "600000.SH", "event_type": "termination",
            "event_date": date(2025, 2, 4), "source": "exchange-b",
            "source_record_id": "b-1", "event_id": "delist-b",
        },
    ]
    rows = lifecycle_intervals_from_events(events)
    listing = next(row for row in rows if row["lifecycle_type"] == "listing")
    assert listing["valid_to"] is None
    assert len([row for row in rows if row["lifecycle_type"] in {"delisting", "termination"}]) == 2


def test_lifecycle_projection_requires_source_record_lineage():
    try:
        lifecycle_intervals_from_events([{
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": None,
        }])
    except ValueError as exc:
        assert "source_record_id" in str(exc)
    else:
        raise AssertionError("missing source record lineage must be rejected")
