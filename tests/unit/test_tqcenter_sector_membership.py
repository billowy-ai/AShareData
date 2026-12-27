from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.sector_membership import (
    TQCenterSectorMembershipCollector,
    fetch_tqcenter_sector_members,
)


def test_tqcenter_sector_members_are_explicit_verified_current_snapshots():
    calls = []
    def fetch(**kwargs):
        calls.append(kwargs)
        return [
            {"Code": "600000.SH", "Name": "浦发银行"},
            {"Code": "000001.SZ", "Name": "平安银行"},
        ]

    rows = fetch_tqcenter_sector_members(
        fetch, "TEST_BLOCK", taxonomy="tdx_industry",
        snapshot_date=date(2026, 12, 19),
        verified_block_codes=["TEST_BLOCK"],
    )
    assert calls == [{
        "block_code": "TEST_BLOCK", "block_type": 0, "list_type": 1,
    }]
    assert [row["security_code"] for row in rows] == ["600000.SH", "000001.SZ"]
    assert all(row["temporal_precision"] == "snapshot_only" for row in rows)
    assert all("valid_from" not in row and "valid_to" not in row for row in rows)


def test_tqcenter_sector_members_reject_unverified_or_empty_blocks():
    with pytest.raises(ValueError, match="pre-verified"):
        fetch_tqcenter_sector_members(
            lambda **_: [{"Code": "600000.SH", "Name": "浦发银行"}],
            "TEST_BLOCK", taxonomy="tdx_industry",
            snapshot_date=date(2026, 12, 19), verified_block_codes=[],
        )
    with pytest.raises(ValueError, match="verify the block code"):
        fetch_tqcenter_sector_members(
            lambda **_: [], "TEST_BLOCK", taxonomy="tdx_industry",
            snapshot_date=date(2026, 12, 19), verified_block_codes=["TEST_BLOCK"],
        )


def test_tqcenter_sector_members_validate_taxonomy_codes_names_and_limits():
    args = {
        "taxonomy": "tdx_concept",
        "snapshot_date": date(2026, 12, 19),
        "verified_block_codes": ["TEST_BLOCK"],
    }
    with pytest.raises(ValueError, match="taxonomy"):
        fetch_tqcenter_sector_members(
            lambda **_: [{"Code": "600000.SH", "Name": "浦发银行"}],
            "TEST_BLOCK", taxonomy="industry", **{k: v for k, v in args.items() if k != "taxonomy"},
        )
    with pytest.raises(ValueError, match="invalid A-share member code"):
        fetch_tqcenter_sector_members(
            lambda **_: [{"Code": "600000", "Name": "浦发银行"}],
            "TEST_BLOCK", **args,
        )
    with pytest.raises(ValueError, match="no Name"):
        fetch_tqcenter_sector_members(
            lambda **_: [{"Code": "600000.SH", "Name": ""}],
            "TEST_BLOCK", **args,
        )
    with pytest.raises(ValueError, match="duplicate member"):
        fetch_tqcenter_sector_members(
            lambda **_: [
                {"Code": "600000.SH", "Name": "浦发银行"},
                {"Code": "600000.SH", "Name": "浦发银行"},
            ],
            "TEST_BLOCK", **args,
        )
    with pytest.raises(ValueError, match="more than 1"):
        fetch_tqcenter_sector_members(
            lambda **_: [
                {"Code": "600000.SH", "Name": "浦发银行"},
                {"Code": "000001.SZ", "Name": "平安银行"},
            ],
            "TEST_BLOCK", max_members=1, **args,
        )


def test_tqcenter_sector_membership_collector_uses_native_client_and_bounded_blocks(monkeypatch):
    from ashare_data.collection import tqcenter_client

    calls = []
    class FakeTQ:
        def get_stock_list_in_sector(self, **kwargs):
            calls.append(kwargs)
            return [{"Code": "600000.SH", "Name": "浦发银行"}]

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    collector = TQCenterSectorMembershipCollector(initialize_path="C:/tdx/sector.py")
    request = CollectionRequest(
        "tqcenter", "sector_membership_raw", "tq-sector-snapshot",
        parameters={
            "block_codes": ["TEST_BLOCK"],
            "taxonomy": "tdx_industry",
            "snapshot_date": today,
            "verified_block_codes": ["TEST_BLOCK"],
            "max_members": 100,
        },
    )
    rows = list(collector.collect(request))
    assert len(rows) == 1
    assert rows[0]["snapshot_date"] == today
    assert calls == [{
        "block_code": "TEST_BLOCK", "block_type": 0, "list_type": 1,
    }]

    too_many = CollectionRequest(
        "tqcenter", "sector_membership_raw", "tq-sector-too-many",
        parameters={
            "block_codes": [f"B{i}" for i in range(11)],
            "taxonomy": "tdx_industry",
            "snapshot_date": today,
            "verified_block_codes": [f"B{i}" for i in range(11)],
        },
    )
    with pytest.raises(ValueError, match="1..10"):
        collector.collect(too_many)


def test_native_tqcenter_sector_fetcher_is_reusable_by_industry_and_concept_pipelines(monkeypatch):
    from ashare_data.collection import tqcenter_client
    from ashare_data.collection.sector_membership import native_tqcenter_sector_fetcher

    calls = []
    class FakeTQ:
        def get_stock_list_in_sector(self, **kwargs):
            calls.append(kwargs)
            return [{"Code": "600000.SH", "Name": "浦发银行"}]

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    fetch_one = native_tqcenter_sector_fetcher(
        taxonomy="tdx_industry", snapshot_date=datetime.now(ZoneInfo("Asia/Shanghai")).date(),
        verified_block_codes=["TEST_BLOCK"], initialize_path="C:/tdx/sector.py",
    )
    assert fetch_one("TEST_BLOCK") == [
        {"Code": "600000.SH", "Name": "浦发银行"},
    ]
    assert calls == [{
        "block_code": "TEST_BLOCK", "block_type": 0, "list_type": 1,
    }]
def test_native_sector_snapshot_cannot_be_backdated():
    from datetime import date
    import pytest
    from ashare_data.collection.sector_membership import _require_current_snapshot

    with pytest.raises(ValueError, match="current-only"):
        _require_current_snapshot(date(2000, 1, 1))
