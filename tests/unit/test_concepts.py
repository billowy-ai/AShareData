from datetime import date, datetime, timezone

import pytest

from ashare_data.collection.concepts import (
    ConceptMemberSnapshotCollector,
    normalize_concept_master,
    normalize_concept_member_snapshot,
    normalize_effective_concept_membership,
    query_concept_members_as_of,
    reconcile_concept_snapshots,
)

STAMP = datetime(2026, 12, 19, tzinfo=timezone.utc)


def test_concept_master_is_taxonomy_versioned_and_bounded():
    rows = normalize_concept_master(
        [{"concept_code": "BK1001", "concept_name": "机器人"}],
        taxonomy="eastmoney_concept", taxonomy_version="provider_current",
        source="fixture", collected_at=STAMP,
    )
    assert rows[0]["concept_code"] == "BK1001"
    assert rows[0]["taxonomy"] == "eastmoney_concept"
    assert rows[0]["taxonomy_version"] == "provider_current"
    with pytest.raises(ValueError, match="duplicate"):
        normalize_concept_master(
            [{"concept_code": "BK1001", "concept_name": "机器人"}] * 2,
            taxonomy="eastmoney_concept", taxonomy_version="provider_current",
            source="fixture", collected_at=STAMP,
        )


def test_concept_snapshot_never_fabricates_validity_dates():
    rows = normalize_concept_member_snapshot(
        [{"member_code": "600000"}, {"member_code": "000001"}],
        taxonomy="eastmoney_concept", taxonomy_version="provider_current",
        concept_code="BK1001", snapshot_date=date(2026, 12, 18),
        source="akshare", collected_at=STAMP,
    )
    assert [r["member_code"] for r in rows] == ["000001.SZ", "600000.SH"]
    assert all("valid_from" not in r for r in rows)


def test_concept_snapshot_rejects_duplicate_empty_and_unknown_codes():
    kwargs = dict(taxonomy="eastmoney_concept", taxonomy_version="current",
                  concept_code="BK1001", snapshot_date=date(2026, 12, 18),
                  source="fixture")
    with pytest.raises(ValueError, match="duplicate"):
        normalize_concept_member_snapshot(
            [{"member_code": "600000"}, {"member_code": "600000.SH"}], **kwargs)
    with pytest.raises(ValueError, match="empty"):
        normalize_concept_member_snapshot([], **kwargs)
    with pytest.raises(ValueError, match="infer exchange"):
        normalize_concept_member_snapshot([{"member_code": "123456"}], **kwargs)


def test_snapshot_reconciliation_marks_observations_only():
    snapshots = []
    for day, members in [
        (date(2026, 12, 17), ["600000.SH", "000001.SZ"]),
        (date(2026, 12, 18), ["600000.SH"]),
    ]:
        snapshots.extend(normalize_concept_member_snapshot(
            [{"member_code": code} for code in members],
            taxonomy="eastmoney_concept", taxonomy_version="current",
            concept_code="BK1001", snapshot_date=day, source="fixture",
            collected_at=STAMP,
        ))
    result = reconcile_concept_snapshots(snapshots)
    removed = next(r for r in result if r["member_code"] == "000001.SZ")
    assert removed["observed_from"] == date(2026, 12, 17)
    assert removed["observed_to"] == date(2026, 12, 18)
    assert removed["temporal_precision"] == "snapshot_only"
    assert "valid_from" not in removed


def test_effective_concept_membership_pit_and_knowledge_cutoff():
    normalized = normalize_effective_concept_membership(
        [{"concept_code": "BK1001", "member_code": "600000.SH",
          "valid_from": date(2024, 1, 1), "valid_to": date(2025, 1, 1),
          "available_at": STAMP, "collected_at": STAMP}],
        taxonomy="official_concept", taxonomy_version="v1", source="official",
    )
    query = dict(taxonomy="official_concept", taxonomy_version="v1",
                 concept_code="BK1001", as_of_date=date(2024, 6, 1))
    assert len(query_concept_members_as_of(normalized, **query)) == 1
    assert query_concept_members_as_of(
        normalized, **query,
        knowledge_cutoff=datetime(2024, 6, 1, tzinfo=timezone.utc),
    ) == []
    assert query_concept_members_as_of(
        normalized, **query, knowledge_cutoff=STAMP,
    )[0]["member_code"] == "600000.SH"


def test_concept_collector_limits_selected_concepts_and_total_rows():
    collector = ConceptMemberSnapshotCollector(
        "tqcenter", lambda _: [{"code": "600000.SH"}],
        member_code_column="code",
    )
    class Request:
        parameters = {
            "concept_codes": ["BK1001"], "snapshot_date": date(2026, 12, 18),
            "taxonomy": "tdx_concept", "taxonomy_version": "client_current",
            "max_rows": 1,
        }
    rows = list(collector.collect(Request()))
    assert rows[0]["concept_code"] == "BK1001"
    assert rows[0]["member_code"] == "600000.SH"
