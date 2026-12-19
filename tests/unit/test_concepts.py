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


def test_akshare_concept_adapters_call_current_endpoints(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.concepts import (
        fetch_akshare_concept_members, fetch_akshare_concept_names,
    )
    calls = []
    class Frame:
        empty = False
        def __init__(self, rows): self.rows = rows
        def to_dict(self, orient):
            assert orient == "records"
            return self.rows
    def names():
        calls.append(("names", {}))
        return Frame([{"板块代码": "BK1001", "板块名称": "机器人"}])
    def members(**kwargs):
        calls.append(("members", kwargs))
        return Frame([{"代码": "600000", "名称": "浦发银行"}])
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        stock_board_concept_name_em=names,
        stock_board_concept_cons_em=members,
    ))
    assert fetch_akshare_concept_names()[0]["板块代码"] == "BK1001"
    assert fetch_akshare_concept_members("机器人")[0]["代码"] == "600000"
    assert calls == [("names", {}), ("members", {"symbol": "机器人"})]


def test_concept_pit_rejects_overlapping_source_intervals():
    rows = []
    for source in ("source_a", "source_b"):
        rows.append({
            "taxonomy": "official", "taxonomy_version": "v1",
            "concept_code": "C1", "member_code": "600000.SH",
            "valid_from": date(2020, 1, 1), "valid_to": None,
            "temporal_precision": "effective_interval",
            "available_at": STAMP, "source": source,
        })
    with pytest.raises(ValueError, match="ambiguous"):
        query_concept_members_as_of(
            rows, taxonomy="official", taxonomy_version="v1",
            concept_code="C1", as_of_date=date(2024, 1, 1),
            knowledge_cutoff=STAMP,
        )


def test_akshare_concept_master_maps_provider_fields():
    from ashare_data.collection.concepts import normalize_akshare_concept_master
    rows = normalize_akshare_concept_master([
        {"板块代码": "BK1001", "板块名称": "机器人"},
    ], collected_at=STAMP)
    assert rows[0]["taxonomy"] == "eastmoney_concept"
    assert rows[0]["taxonomy_version"] == "provider_current"
    assert rows[0]["concept_code"] == "BK1001"
    assert rows[0]["concept_name"] == "机器人"


def test_tqcenter_raw_concept_snapshot_passes_verified_block_code_not_display_name():
    import importlib.util
    from pathlib import Path
    from ashare_data.collection.protocol import CollectionRequest

    script = Path(__file__).resolve().parents[2] / "scripts/collect_concept_members.py"
    spec = importlib.util.spec_from_file_location("collect_concept_members_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    def fetch_one(block_code):
        calls.append(block_code)
        return [{"Code": "600000.SH", "Name": "浦发银行"}]

    collector = module.RawConceptSnapshotCollector("tqcenter", fetch_one, "Code")
    request = CollectionRequest(
        "tqcenter", "concept_member_snapshots", "tq-concept-block",
        parameters={
            "concept_codes": ["TEST_BLOCK"],
            "concept_name_by_code": {"TEST_BLOCK": "测试概念"},
            "snapshot_date": date(2026, 12, 19),
            "max_rows": 10,
        },
    )
    rows = list(collector.collect(request))
    assert calls == ["TEST_BLOCK"]
    assert rows[0]["concept_code"] == "TEST_BLOCK"
    assert rows[0]["concept_name"] == "测试概念"
    assert rows[0]["member_code"] == "600000.SH"
