from datetime import date

import pytest

from ashare_data.security_lifecycle import (
    build_lifecycle_events, name_as_of, normalize_code_history,
    normalize_name_history,
)


def test_lifecycle_events_keep_distinct_dates_and_skip_unknowns():
    rows = build_lifecycle_events({
        "security_code": "600000.SH",
        "list_date": "1999-11-10",
        "last_trade_date": "2024-05-30",
        "delisting_date": "2024-06-03",
        "termination_date": None,
        "delist_date": None,
        "delist_reason": "sample reason",
        "announcement_date": "2024-05-20",
    }, source="fixture", source_record_id="record-1")
    assert [row["event_type"] for row in rows] == ["listing", "last_trade", "delisting"]
    assert [row["event_date"] for row in rows] == [
        date(1999, 11, 10), date(2024, 5, 30), date(2024, 6, 3)
    ]
    assert rows[-1]["reason"] == "sample reason"
    assert len({row["event_id"] for row in rows}) == 3


def test_lifecycle_event_does_not_infer_delisting_from_status():
    rows = build_lifecycle_events(
        {"security_code": "600000.SH", "list_status": "delisted"},
        source="fixture",
    )
    assert rows == []


def test_name_history_point_in_time_and_open_interval():
    rows = normalize_name_history([
        {"security_code": "600000.SH", "security_name": "旧名称",
         "valid_from": "1999-11-10", "valid_to": "2003-01-01"},
        {"security_code": "600000.SH", "security_name": "浦发银行",
         "valid_from": "2003-01-01", "valid_to": None},
    ], source="fixture")
    assert name_as_of(rows, "600000.SH", date(2000, 1, 1)) == "旧名称"
    assert name_as_of(rows, "600000.SH", date(2026, 1, 1)) == "浦发银行"
    assert name_as_of(rows, "600000.SH", date(1999, 1, 1)) is None


def test_name_history_rejects_overlapping_intervals():
    with pytest.raises(ValueError, match="overlapping"):
        normalize_name_history([
            {"security_code": "600000.SH", "security_name": "A",
             "valid_from": "2000-01-01", "valid_to": "2002-01-01"},
            {"security_code": "600000.SH", "security_name": "B",
             "valid_from": "2001-01-01", "valid_to": None},
        ], source="fixture")


def test_code_history_requires_explicit_successor_and_valid_interval():
    rows = normalize_code_history([{
        "security_code": "600000.SH", "successor_security_code": "600001.SH",
        "valid_from": "2020-01-01", "valid_to": None,
        "announcement_date": "2019-12-20", "reason": "code change",
    }], source="fixture")
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["successor_security_code"] == "600001.SH"
    with pytest.raises(ValueError, match="must differ"):
        normalize_code_history([{
            "security_code": "600000.SH", "successor_security_code": "600000.SH",
            "valid_from": "2020-01-01",
        }], source="fixture")


def test_schema_registry_contains_pit_security_history_datasets():
    from pathlib import Path
    from ashare_data.schema.registry import load_registry
    root = Path(__file__).resolve().parents[2]
    datasets = load_registry(root / "configs/schemas/registry.yaml")["datasets"]
    assert {"security_lifecycle_events", "security_name_history",
            "security_code_history"} <= set(datasets)
