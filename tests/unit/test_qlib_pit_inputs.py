from datetime import datetime, timezone

from scripts.audit_qlib_pit_inputs import audit_pit_dataset


def test_financial_facts_require_announcement_and_available_at():
    rows = [
        {
            "security_code": "600000.SH",
            "announcement_date": "2026-03-31",
            "available_at": datetime(2026, 3, 31, 16, 0, tzinfo=timezone.utc),
            "collected_at": datetime(2026, 4, 1, 1, 0, tzinfo=timezone.utc),
            "source": "tqcenter",
            "source_record_id": "financial-1",
        },
        {
            "security_code": "000001.SZ",
            "announcement_date": None,
            "available_at": datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc),
            "collected_at": datetime(2026, 4, 2, 0, 0, tzinfo=timezone.utc),
            "source": "akshare",
        },
    ]
    report = audit_pit_dataset(rows, dataset="financial_facts")
    assert report["pit_usable_count"] == 1
    assert report["excluded_count"] == 1
    assert report["reason_counts"]["missing_announcement_date"] == 1
    assert report["status"] == "coverage_gap"


def test_shareholder_activity_without_announcement_or_available_time_is_excluded():
    rows = [{
        "security_code": "600000.SH",
        "announcement_date": "2026-04-01",
        "available_at": None,
        "collected_at": datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc),
        "source": "akshare",
        "source_record_id": "holder-1",
    }]
    report = audit_pit_dataset(rows, dataset="shareholder_market_activity")
    assert report["pit_usable_count"] == 0
    assert report["reason_counts"]["missing_or_invalid_available_at"] == 1


def test_pledge_requires_explicit_pit_flag_and_available_at_not_observation_date():
    rows = [
        {
            "security_code": "600000.SH",
            "observation_date": "2026-04-01",
            "available_at": datetime(2026, 4, 2, 0, 0, tzinfo=timezone.utc),
            "pit_usable": False,
            "source": "akshare",
            "source_record_id": "pledge-1",
        },
        {
            "security_code": "000001.SZ",
            "observation_date": "2026-04-01",
            "available_at": datetime(2026, 4, 2, 0, 0, tzinfo=timezone.utc),
            "pit_usable": True,
            "source": "verified",
            "source_record_id": "pledge-2",
            "collected_at": datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc),
        },
    ]
    report = audit_pit_dataset(rows, dataset="shareholder_pledge")
    assert report["pit_usable_count"] == 1
    assert report["reason_counts"]["source_not_declared_pit_usable"] == 1


def test_pledge_declared_pit_usable_without_timestamp_is_rejected():
    rows = [{
        "security_code": "600000.SH",
        "observation_date": "2026-04-01",
        "available_at": None,
        "pit_usable": True,
        "source": "source",
        "source_record_id": "pledge-1",
    }]
    report = audit_pit_dataset(rows, dataset="shareholder_pledge")
    assert report["pit_usable_count"] == 0
    assert report["reason_counts"]["missing_or_invalid_available_at"] == 1


def test_availability_before_announcement_is_not_pit_usable():
    rows = [{
        "security_code": "600000.SH",
        "announcement_date": "2026-04-02",
        "available_at": datetime(2026, 4, 1, 15, 0, tzinfo=timezone.utc),
        "collected_at": datetime(2026, 4, 3, 0, 0, tzinfo=timezone.utc),
        "source": "tqcenter",
    }]
    report = audit_pit_dataset(rows, dataset="financial_facts")
    assert report["pit_usable_count"] == 0
    assert report["reason_counts"]["available_before_announcement"] == 1
