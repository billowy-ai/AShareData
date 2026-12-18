import sys
from types import SimpleNamespace
from datetime import date, datetime, timezone

import pytest

from ashare_data.collection.industry_members import (
    IndustryMemberSnapshotCollector,
    normalize_effective_membership,
    normalize_industry_member_snapshot,
    query_industry_members_as_of,
    reconcile_membership_snapshots,
)

STAMP = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)


def test_snapshot_normalization_preserves_taxonomy_and_observation_time():
    rows = normalize_industry_member_snapshot(
        [{"industry_code": "801010", "member_code": "600000"}],
        classification_system="sw", classification_version="2021",
        snapshot_date=date(2026, 12, 18), source="fixture",
        collected_at=STAMP,
    )
    assert rows[0]["snapshot_date"] == date(2026, 12, 18)
    assert rows[0]["member_code"] == "600000.SH"
    assert rows[0]["available_at"] == STAMP
    assert "valid_from" not in rows[0]


def test_snapshot_normalization_rejects_duplicates_and_empty_inputs():
    args = dict(classification_system="sw", classification_version="2021",
                snapshot_date=date(2026, 12, 18), source="fixture")
    row = {"industry_code": "801010", "member_code": "600000.SH"}
    with pytest.raises(ValueError, match="duplicate"):
        normalize_industry_member_snapshot([row, row], **args)
    with pytest.raises(ValueError, match="empty"):
        normalize_industry_member_snapshot([], **args)


def test_snapshot_reconciliation_never_invents_effective_dates():
    snapshots = []
    for day in (date(2026, 12, 17), date(2026, 12, 18)):
        snapshots.extend(normalize_industry_member_snapshot(
            [{"industry_code": "801010", "member_code": "600000.SH"}],
            classification_system="sw", classification_version="2021",
            snapshot_date=day, source="fixture", collected_at=STAMP,
        ))
    snapshots.extend(normalize_industry_member_snapshot(
        [{"industry_code": "801010", "member_code": "600016.SH"}],
        classification_system="sw", classification_version="2021",
        snapshot_date=date(2026, 12, 19), source="fixture", collected_at=STAMP,
    ))
    result = reconcile_membership_snapshots(snapshots)
    first_member = next(row for row in result if row["member_code"] == "600000.SH")
    assert first_member["observed_from"] == date(2026, 12, 17)
    assert first_member["observed_to"] == date(2026, 12, 19)
    assert first_member["temporal_precision"] == "snapshot_only"
    assert "valid_from" not in first_member


def test_explicit_effective_membership_and_pit_cutoff():
    row = {
        "industry_code": "801010", "member_code": "600000.SH",
        "valid_from": date(2024, 1, 1), "valid_to": date(2025, 1, 1),
        "available_at": STAMP, "collected_at": STAMP,
    }
    normalized = normalize_effective_membership(
        [row], classification_system="sw", classification_version="2021",
        source="official",
    )
    assert normalized[0]["temporal_precision"] == "effective_interval"
    query = dict(classification_system="sw", classification_version="2021",
                 industry_code="801010", as_of_date=date(2024, 6, 1))
    assert len(query_industry_members_as_of(normalized, **query)) == 1
    assert query_industry_members_as_of(
        normalized, **query,
        knowledge_cutoff=datetime(2024, 6, 1, tzinfo=timezone.utc),
    ) == []
    assert len(query_industry_members_as_of(
        normalized, **query, knowledge_cutoff=STAMP)) == 1
    assert query_industry_members_as_of(
        normalized, **{**query, "as_of_date": date(2025, 1, 1)},
        knowledge_cutoff=STAMP) == []


def test_pit_excludes_snapshot_only_and_separates_taxonomy_versions():
    rows = [
        {"classification_system": "sw", "classification_version": "2021",
         "industry_code": "801010", "member_code": "600000.SH",
         "valid_from": date(2020, 1, 1), "valid_to": None,
         "temporal_precision": "effective_interval", "available_at": STAMP},
        {"classification_system": "sw", "classification_version": "2021",
         "industry_code": "801010", "member_code": "600001.SZ",
         "temporal_precision": "snapshot_only"},
    ]
    result = query_industry_members_as_of(
        rows, classification_system="sw", classification_version="2021",
        industry_code="801010", as_of_date=date(2024, 1, 1),
        knowledge_cutoff=STAMP,
    )
    assert [item["member_code"] for item in result] == ["600000.SH"]
    assert query_industry_members_as_of(
        rows, classification_system="sw", classification_version="2022",
        industry_code="801010", as_of_date=date(2024, 1, 1),
        knowledge_cutoff=STAMP,
    ) == []


def test_effective_membership_rejects_invalid_interval_and_missing_evidence():
    common = dict(classification_system="sw", classification_version="2021",
                  source="official")
    row = {"industry_code": "801010", "member_code": "600000.SH",
           "valid_from": date(2024, 1, 1), "valid_to": date(2024, 1, 1),
           "available_at": STAMP, "collected_at": STAMP}
    with pytest.raises(ValueError, match="later"):
        normalize_effective_membership([row], **common)
    row["valid_to"] = None
    row["available_at"] = None
    with pytest.raises(ValueError, match="requires"):
        normalize_effective_membership([row], **common)


def test_pit_rejects_overlapping_effective_intervals():
    rows = []
    for source in ("official_a", "official_b"):
        rows.append({
            "classification_system": "sw", "classification_version": "2021",
            "industry_code": "801010", "member_code": "600000.SH",
            "valid_from": date(2020, 1, 1), "valid_to": None,
            "temporal_precision": "effective_interval", "available_at": STAMP,
            "source": source,
        })
    with pytest.raises(ValueError, match="ambiguous"):
        query_industry_members_as_of(
            rows, classification_system="sw", classification_version="2021",
            industry_code="801010", as_of_date=date(2024, 1, 1),
            knowledge_cutoff=STAMP,
        )



def test_member_snapshot_collector_is_bounded_and_maps_industry_codes():
    from ashare_data.collection.protocol import CollectionRequest

    collector = IndustryMemberSnapshotCollector(
        "tqcenter",
        lambda code: [{"member": "600000.SH"}, {"member": "600016.SH"}],
        member_code_column="member",
    )
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_member_snapshots",
        run_id="members-small", parameters={
            "industry_codes": ["801010"], "snapshot_date": date(2026, 12, 18),
            "max_rows": 2,
        },
    )
    result = list(collector.collect(request))
    assert [row["member_code"] for row in result] == ["600000.SH", "600016.SH"]
    assert all(row["industry_code"] == "801010" for row in result)


def test_member_snapshot_collector_rejects_duplicates_and_row_limit():
    from ashare_data.collection.protocol import CollectionRequest

    collector = IndustryMemberSnapshotCollector(
        "tqcenter", lambda _: [{"member": "600000.SH"}, {"member": "600000.SH"}],
        member_code_column="member",
    )
    request = CollectionRequest(
        source_id="tqcenter", dataset_name="industry_member_snapshots",
        run_id="members-duplicate", parameters={
            "industry_codes": ["801010"], "snapshot_date": date(2026, 12, 18),
        },
    )
    with pytest.raises(ValueError, match="duplicate"):
        list(collector.collect(request))



def test_member_code_normalization_rejects_unknown_exchange_prefix():
    with pytest.raises(ValueError, match="infer exchange"):
        normalize_industry_member_snapshot(
            [{"industry_code": "801010", "member_code": "123456"}],
            classification_system="sw", classification_version="2021",
            snapshot_date=date(2026, 12, 18), source="fixture",
        )



def test_akshare_adapter_calls_current_industry_constituent_endpoint(monkeypatch):
    calls = {}

    class Frame:
        empty = False
        def to_dict(self, orient):
            calls["orient"] = orient
            return [{"代码": "600000", "名称": "浦发银行"}]

    def fetch(**kwargs):
        calls["kwargs"] = kwargs
        return Frame()

    monkeypatch.setitem(sys.modules, "akshare",
                        SimpleNamespace(stock_board_industry_cons_em=fetch))
    from ashare_data.collection.industry_members import fetch_akshare_industry_members
    rows = fetch_akshare_industry_members("银行")
    assert calls["kwargs"] == {"symbol": "银行"}
    assert calls["orient"] == "records"
    assert rows[0]["代码"] == "600000"
