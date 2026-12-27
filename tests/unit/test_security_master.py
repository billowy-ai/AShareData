from datetime import datetime, timezone, date
import pytest
from ashare_data.security_master import security_code, optional_date, map_akshare_rows, map_tqcenter_record

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_codes():
    assert security_code("000001", "sz") == "000001.SZ"
    assert security_code("430047.BJ", "BJ") == "430047.BJ"
    for code, exchange in [("000001.SH", "SZ"), ("123", "SH"), ("600000", "XX")]:
        with pytest.raises(ValueError):
            security_code(code, exchange)


def test_dates():
    assert optional_date("20240102") == date(2024, 1, 2)
    assert optional_date("--") is None
    with pytest.raises(ValueError):
        optional_date("20240231")


def test_ak_sample():
    rows = map_akshare_rows([{"代码": "600000", "名称": "样本"}],
        exchange="SH", columns={"code": "代码", "name": "名称"},
        collected_at=NOW, status="listed")
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["list_date"] is None
    assert rows[0]["source"] == "akshare"


def test_limit():
    with pytest.raises(ValueError):
        map_akshare_rows([{"c": "600000"}] * 11, exchange="SH",
            columns={"code": "c"}, collected_at=NOW)


def test_tq_offline():
    row = map_tqcenter_record({"Code": "000001", "Name": "样本"},
        exchange="SZ", columns={"code": "Code", "name": "Name"}, collected_at=NOW)
    assert row["source"] == "tqcenter"
    assert row["list_status"] == "unknown"
    assert row["security_type"] == "unknown"
    with pytest.raises(ValueError):
        map_tqcenter_record({"c": "000001"}, exchange="SZ",
            columns={"code": "c"}, collected_at=datetime(2026, 1, 1))


def test_tqcenter_batch_security_master_is_bounded_and_preserves_provider_fields():
    from ashare_data.collection.security_master import (
        TQCenterBatchSecurityMasterCollector, TQCENTER_SECURITY_COLUMNS,
    )
    from ashare_data.collection.protocol import CollectionRequest

    calls = []
    def fake_batch(**kwargs):
        calls.append(kwargs)
        return {
            "600000.SH": {"Name": "浦发银行", "J_start": "19991110",
                          "IsSTGP": "0", "J_gdrs": "151091.00", "ErrorId": "0"},
            "000001.SZ": {"Name": "平安银行", "J_start": "19910403",
                          "IsSTGP": "0", "ErrorId": "0"},
        }

    collector = TQCenterBatchSecurityMasterCollector(fake_batch)
    request = CollectionRequest(
        "tqcenter", "security_master", "tq-batch-security",
        security_codes=("600000.SH", "000001.SZ"),
    )
    rows = list(collector.collect(request))
    assert len(calls) == 1
    assert calls[0] == {
        "stock_list": ["600000.SH", "000001.SZ"],
        "field_list": [], "return_df": False,
    }
    assert [row["security_code"] for row in rows] == ["600000.SH", "000001.SZ"]
    assert rows[0]["Code"] == "600000"
    assert rows[0]["IsSTGP"] == "0"
    assert TQCENTER_SECURITY_COLUMNS == {
        "code": "Code", "name": "Name", "list_date": "J_start",
    }


def test_tqcenter_batch_security_master_rejects_unbounded_or_incomplete_results():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    with pytest.raises(ValueError, match="1..10"):
        fetch_tqcenter_stock_info_batch([], get_stock_info_batch=lambda **_: {})
    with pytest.raises(ValueError, match="1..10"):
        fetch_tqcenter_stock_info_batch(
            [f"{i:06d}.SZ" for i in range(1, 12)],
            get_stock_info_batch=lambda **_: {},
        )
    with pytest.raises(ValueError, match="omitted"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH", "000001.SZ"],
            get_stock_info_batch=lambda **_: {
                "600000.SH": {"Name": "浦发银行"},
            },
        )
    with pytest.raises(ValueError, match="unrequested"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {
                "000001.SZ": {"Name": "平安银行"},
            },
        )


def test_tqcenter_batch_security_master_rejects_provider_errors_and_bad_identity():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    with pytest.raises(RuntimeError, match="ErrorId"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {
                "600000.SH": {"Name": "浦发银行", "ErrorId": "7"},
            },
        )
    with pytest.raises(ValueError, match="identity"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {
                "600000.SH": {"Name": "浦发银行", "Code": "000001"},
            },
        )
    with pytest.raises(ValueError, match="no Name"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {"600000.SH": {"Name": ""}},
        )


def test_optional_date_accepts_integral_numeric_provider_date():
    from ashare_data.security_master import optional_date

    assert optional_date(19991110.0) == date(1999, 11, 10)



def test_tqcenter_batch_rejects_provider_code_with_conflicting_exchange():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    with pytest.raises(ValueError, match="identity"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {
                "600000.SH": {"Code": "600000.SZ", "Name": "浦发银行"},
            },
        )


def test_tqcenter_batch_rejects_duplicate_or_blank_requested_fields():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    provider = lambda **_: {"600000.SH": {"Name": "浦发银行"}}
    with pytest.raises(ValueError, match="duplicate"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"], get_stock_info_batch=provider,
            field_list=["Name", "Name"],
        )
    with pytest.raises(ValueError, match="non-empty"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"], get_stock_info_batch=provider,
            field_list=["Name", "  "],
        )


def test_tqcenter_batch_code_is_taken_from_response_key():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    calls = []
    def provider(**kwargs):
        calls.append(kwargs)
        return {"600000.SH": {"Name": "浦发银行", "J_start": "19991110"}}

    rows = fetch_tqcenter_stock_info_batch(
        ["600000.SH"], get_stock_info_batch=provider, field_list=["Code", "J_start"],
    )
    assert calls[0]["field_list"] == ["J_start", "Name"]
    assert rows[0]["Code"] == "600000"
    assert rows[0]["security_code"] == "600000.SH"


def test_tqcenter_security_type_requires_explicit_classification():
    row = map_tqcenter_record(
        {"Code": "510300", "Name": "沪深300ETF"},
        exchange="SH",
        columns={"code": "Code", "name": "Name"},
        collected_at=NOW,
    )
    assert row["security_type"] == "unknown"

    classified = map_tqcenter_record(
        {"Code": "510300", "Name": "沪深300ETF"},
        exchange="SH",
        columns={"code": "Code", "name": "Name"},
        collected_at=NOW,
        security_type="fund",
    )
    assert classified["security_type"] == "fund"



def test_tqcenter_batch_requires_all_explicitly_requested_fields():
    from ashare_data.collection.security_master import fetch_tqcenter_stock_info_batch

    with pytest.raises(ValueError, match="omitted requested fields"):
        fetch_tqcenter_stock_info_batch(
            ["600000.SH"],
            get_stock_info_batch=lambda **_: {
                "600000.SH": {"Name": "浦发银行", "J_start": "19991110"},
            },
            field_list=["Name", "J_start", "IsSTGP"],
        )


def test_tqcenter_a_share_universe_combines_sh_sz_and_bse_stock_categories():
    from ashare_data.collection.security_master import fetch_tqcenter_a_share_universe

    calls = []
    def fake_stock_list(**kwargs):
        calls.append(kwargs)
        if kwargs["market"] == "50":
            return [
                {"Code": "600000.SH", "Name": "浦发银行"},
                {"Code": "000001.SZ", "Name": "平安银行"},
            ]
        return [{"Code": "430047.BJ", "Name": "诺思兰德"}]

    rows = fetch_tqcenter_a_share_universe(get_stock_list=fake_stock_list)
    assert calls == [
        {"market": "50", "list_type": 1}, {"market": "53", "list_type": 1},
    ]
    assert [row["security_code"] for row in rows] == [
        "600000.SH", "000001.SZ", "430047.BJ",
    ]
    assert all(row["security_type"] == "stock" for row in rows)
    assert [row["universe_market"] for row in rows] == ["50", "50", "53"]


def test_tqcenter_a_share_universe_rejects_invalid_or_duplicate_records():
    from ashare_data.collection.security_master import fetch_tqcenter_a_share_universe

    with pytest.raises(ValueError, match="empty"):
        fetch_tqcenter_a_share_universe(get_stock_list=lambda **_: [])
    def duplicate_provider(**kwargs):
        if kwargs["market"] == "50":
            return [
                {"Code": "600000.SH", "Name": "浦发银行"},
                {"Code": "600000.SH", "Name": "浦发银行"},
            ]
        return [{"Code": "430047.BJ", "Name": "诺思兰德"}]

    with pytest.raises(ValueError, match="duplicate"):
        fetch_tqcenter_a_share_universe(get_stock_list=duplicate_provider)
    with pytest.raises(ValueError, match="suffix"):
        fetch_tqcenter_a_share_universe(get_stock_list=lambda **_: [
            {"Code": "600000", "Name": "浦发银行"},
        ])


def test_tqcenter_a_share_universe_collector_rejects_other_market_categories():
    from ashare_data.collection.security_master import TQCenterAShareUniverseCollector
    from ashare_data.collection.protocol import CollectionRequest

    collector = TQCenterAShareUniverseCollector(
        lambda **_: [{"Code": "600000.SH", "Name": "浦发银行"}]
    )
    request = CollectionRequest(
        "tqcenter", "security_universe", "tq-universe",
        parameters={"market": "31"},
    )
    with pytest.raises(ValueError, match=r"market='50\+53'"):
        list(collector.collect(request))



def test_tqcenter_discovered_stock_type_flows_into_normalized_security_master():
    from ashare_data.collection.security_master import normalize_record

    row = normalize_record(
        {"security_code": "600000.SH", "Code": "600000", "Name": "浦发银行"},
        source="tqcenter",
        columns={"code": "Code", "name": "Name"},
        collected_at=NOW,
        security_type="stock",
    )
    assert row["security_type"] == "stock"
