from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from ashare_data.collection.index_constituents import (
    IndexConstituentSnapshotCollector,
    normalize_index_constituent_snapshot,
    tqcenter_index_constituent_collector,
    baostock_index_constituent_collector,
    fetch_baostock_index_constituents,
    fetch_akshare_current_index_constituents,
)

DAY = date(2026, 12, 18)


def test_normalize_snapshot_preserves_requested_and_source_dates():
    rows = normalize_index_constituent_snapshot(
        [{"code": "600000", "name": "浦发银行", "weight": "1.25", "updateDate": "2026-12-11"}],
        index_code="000300.SH", snapshot_date=DAY, source="baostock",
        columns={"security_code": "code", "security_name": "name"},
        source_update_date_field="updateDate",
        collected_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
    )
    assert rows[0]["snapshot_date"] == DAY
    assert rows[0]["source_update_date"] == date(2026, 12, 11)
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["weight"] == Decimal("1.25")
    assert rows[0]["weight_unit"] == "provider_native"


def test_missing_update_date_stays_null_and_weight_is_optional():
    rows = normalize_index_constituent_snapshot(
        [{"code": "000001", "name": "平安银行"}],
        index_code="000300.SH", snapshot_date=DAY, source="tqcenter",
        columns={"security_code": "code", "security_name": "name"},
    )
    assert rows[0]["source_update_date"] is None
    assert rows[0]["weight"] is None
    assert rows[0]["weight_unit"] is None


@pytest.mark.parametrize("rows", [[], [{"code": "600000"}, {"code": "600000"}]])
def test_empty_or_duplicate_snapshot_rejected(rows):
    with pytest.raises(ValueError):
        normalize_index_constituent_snapshot(
            rows, index_code="000300.SH", snapshot_date=DAY, source="fixture",
            columns={"security_code": "code"},
        )


def test_invalid_weight_rejected():
    with pytest.raises(ValueError):
        normalize_index_constituent_snapshot(
            [{"code": "600000", "weight": "-1"}],
            index_code="000300.SH", snapshot_date=DAY, source="fixture",
            columns={"security_code": "code"},
        )


def test_injected_tqcenter_collector_does_not_need_windows_client():
    collector = tqcenter_index_constituent_collector(
        lambda code, day: [{"code": "600000", "name": "浦发银行"}],
        columns={"security_code": "code", "security_name": "name"},
    )
    result = collector.collect_one("000300.SH", DAY)
    assert result[0]["source"] == "tqcenter"
    assert result[0]["source_update_date"] is None


def test_baostock_adapter_restricts_unsupported_indices():
    with pytest.raises(ValueError, match="unsupported"):
        fetch_baostock_index_constituents("399001.SZ", DAY)


def test_collector_rejects_empty_source_response():
    collector = IndexConstituentSnapshotCollector("tqcenter", lambda code, day: [])
    with pytest.raises(ValueError, match="empty"):
        collector.collect_one("000300.SH", DAY)


def test_collector_implements_raw_collection_request_contract():
    from ashare_data.collection.protocol import CollectionRequest
    collector = IndexConstituentSnapshotCollector(
        "tqcenter", lambda code, day: [{"member": "600000", "label": "浦发银行"}],
    )
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="index_constituent_snapshots",
        run_id="fixture-20261218", start_date=DAY, end_date=DAY,
        security_codes=("000300.SH",), parameters={"snapshot_date": DAY.isoformat()},
    )
    raw = list(collector.collect(request))
    assert raw == [{
        "member": "600000", "label": "浦发银行",
        "index_code": "000300.SH", "snapshot_date": DAY.isoformat(),
    }]


def test_collector_rejects_snapshot_date_outside_request_bounds():
    from ashare_data.collection.protocol import CollectionRequest
    collector = IndexConstituentSnapshotCollector("tqcenter", lambda code, day: [{"code": "600000"}])
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="index_constituent_snapshots",
        run_id="fixture-bad-date", start_date=date(2026, 12, 17), end_date=DAY,
        security_codes=("000300.SH",), parameters={"snapshot_date": DAY.isoformat()},
    )
    with pytest.raises(ValueError, match="date bounds"):
        list(collector.collect(request))


def test_baostock_exchange_prefix_is_normalized():
    rows = normalize_index_constituent_snapshot(
        [{"code": "sh.600000", "code_name": "浦发银行", "updateDate": "2026-12-11"}],
        index_code="000300.SH", snapshot_date=DAY, source="baostock",
        columns={"security_code": "code", "security_name": "code_name"},
        source_update_date_field="updateDate",
    )
    assert rows[0]["security_code"] == "600000.SH"


def test_akshare_current_snapshot_rejects_historical_query_date():
    with pytest.raises(ValueError, match="current-snapshot-only"):
        fetch_akshare_current_index_constituents("000300.SH", date(2020, 1, 2))


def test_beijing_constituent_code_is_normalized():
    rows = normalize_index_constituent_snapshot(
        [{"code": "430047", "name": "诺思兰德"}],
        index_code="000300.SH", snapshot_date=DAY, source="fixture",
        columns={"security_code": "code", "security_name": "name"},
    )
    assert rows[0]["security_code"] == "430047.BJ"
