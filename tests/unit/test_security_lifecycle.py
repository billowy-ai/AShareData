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



def test_baostock_basic_dates_become_listing_and_delisting_events():
    from ashare_data.security_lifecycle import build_baostock_lifecycle_events

    rows = build_baostock_lifecycle_events({
        "code": "sh.600001", "code_name": "邯郸钢铁", "type": "1",
        "status": "0", "ipoDate": "1998-01-22", "outDate": "2009-12-29",
    })
    assert [row["security_code"] for row in rows] == ["600001.SH", "600001.SH"]
    assert [row["event_type"] for row in rows] == ["listing", "delisting"]
    assert [row["event_date"] for row in rows] == [
        date(1998, 1, 22), date(2009, 12, 29),
    ]
    assert all(row["source"] == "baostock.query_stock_basic" for row in rows)


def test_baostock_status_never_infers_missing_delisting_date():
    from ashare_data.security_lifecycle import build_baostock_lifecycle_events

    rows = build_baostock_lifecycle_events({
        "code": "sz.000001", "type": "1", "status": "0",
        "ipoDate": "1991-04-03", "outDate": "",
    })
    assert [row["event_type"] for row in rows] == ["listing"]


def test_baostock_lifecycle_rejects_non_stock_and_unknown_exchange():
    from ashare_data.security_lifecycle import build_baostock_lifecycle_events

    with pytest.raises(ValueError, match="stock"):
        build_baostock_lifecycle_events({"code": "sh.000001", "type": "2"})
    with pytest.raises(ValueError, match="exchange"):
        build_baostock_lifecycle_events({
            "code": "xx.430047", "type": "1", "ipoDate": "2014-01-01",
        })


def test_tqcenter_lifecycle_uses_j_start_but_never_infers_delisting_from_flag():
    from ashare_data.security_lifecycle import build_tqcenter_lifecycle_events

    rows = build_tqcenter_lifecycle_events({
        "security_code": "600000.SH", "J_start": "19991110",
        "IsQuitGP": "1",
    })
    assert len(rows) == 1
    assert rows[0]["event_type"] == "listing"
    assert rows[0]["event_date"] == date(1999, 11, 10)



def test_security_code_as_of_resolves_explicit_successor_chain():
    from ashare_data.security_lifecycle import normalize_code_history, security_code_as_of

    rows = normalize_code_history([
        {
            "security_code": "000001.SZ",
            "successor_security_code": "000002.SZ",
            "valid_from": "2000-01-01", "valid_to": "2010-01-01",
        },
        {
            "security_code": "000002.SZ",
            "successor_security_code": "000003.SZ",
            "valid_from": "2010-01-01", "valid_to": "2020-01-01",
        },
    ], source="fixture")
    assert security_code_as_of(rows, "000001.SZ", date(2005, 1, 1)) == "000001.SZ"
    assert security_code_as_of(rows, "000001.SZ", date(2015, 1, 1)) == "000002.SZ"
    assert security_code_as_of(rows, "000001.SZ", date(2021, 1, 1)) == "000003.SZ"


def test_security_code_as_of_rejects_datetime_and_returns_none_before_first_validity():
    from datetime import datetime, timezone
    from ashare_data.security_lifecycle import normalize_code_history, security_code_as_of

    rows = normalize_code_history([{
        "security_code": "000001.SZ",
        "successor_security_code": "000002.SZ",
        "valid_from": "2000-01-01", "valid_to": "2010-01-01",
    }], source="fixture")
    assert security_code_as_of(rows, "000001.SZ", date(1999, 12, 31)) is None
    with pytest.raises(TypeError, match="datetime.date"):
        security_code_as_of(rows, "000001.SZ", datetime(2005, 1, 1, tzinfo=timezone.utc))



def test_security_code_as_of_follows_expired_interval_before_later_interval():
    from ashare_data.security_lifecycle import normalize_code_history, security_code_as_of

    rows = normalize_code_history([
        {
            "security_code": "000001.SZ",
            "successor_security_code": "000002.SZ",
            "valid_from": "2000-01-01", "valid_to": "2010-01-01",
        },
        {
            "security_code": "000001.SZ",
            "successor_security_code": "000003.SZ",
            "valid_from": "2015-01-01", "valid_to": "2020-01-01",
        },
    ], source="fixture")
    assert security_code_as_of(rows, "000001.SZ", date(2012, 1, 1)) == "000002.SZ"



def test_security_name_as_of_rejects_datetime_cutoff():
    from datetime import datetime, timezone
    from ashare_data.security_lifecycle import name_as_of

    with pytest.raises(TypeError, match="datetime.date"):
        name_as_of([], "600000.SH", datetime(2026, 1, 1, tzinfo=timezone.utc))
