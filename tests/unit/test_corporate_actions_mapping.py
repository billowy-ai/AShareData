from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from ashare_data.corporate_actions import calculate_adjustment_factors, normalize_corporate_actions
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.corporate_actions_mapping import (
    normalize_corporate_action_source_rows,
    prepare_corporate_actions_raw_rows,
    compare_corporate_action_sources,
    publish_corporate_action_batch,
    collect_and_publish_corporate_actions,
    map_akshare_cninfo_dividend_row,
    map_akshare_cninfo_dividend_rows,
    map_baostock_dividend_row,
    map_baostock_dividend_rows,
    map_tqcenter_dividend_row,
    reconcile_corporate_action_facts,
    normalize_reconciled_corporate_action_sources,
    publish_reconciled_corporate_action_batch,
)

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def _publish_stock_daily_fixture(catalog, tmp_path, rows, run_id):
    """Register fixture closes through the same manifest path as production."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    normalized = []
    for index, row in enumerate(rows):
        close = float(row["close"])
        normalized.append({
            "security_code": row["security_code"],
            "trade_date": row["trade_date"],
            "open": close, "high": close, "low": close, "close": close,
            "volume": 1000, "turnover": 10000.0,
            "source": "tqcenter",
            "source_record_id": f"{run_id}:{index}",
            "collected_at": NOW,
        })
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report = build_dataset_table(
        normalized, dataset_name="stock_daily",
        registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id=run_id,
    )
    return publish_dataset(
        table, dataset_name="stock_daily",
        path=tmp_path / "data" / "normalized" / "market" / "stock_daily" / f"{run_id}.parquet",
        data_root=tmp_path / "data", manifest_root=tmp_path / "manifests",
        catalog=catalog, source_id="tqcenter", run_id=run_id,
        dataset_version="1.0.0",
        schema_registry_path=root / "configs/schemas/registry.yaml",
        code_version="test", quality_report=report,
    )


def test_akshare_cninfo_per_ten_values_are_scaled_to_per_share():
    row = map_akshare_cninfo_dividend_row("600000.SH", {
        "实施方案公告日期": "2025-06-01",
        "股权登记日": "2025-06-09",
        "除权日": "2025-06-10",
        "派息日": "2025-06-10",
        "股份到账日": "2025-06-11",
        "派息比例": 2.5,
        "送股比例": 1.2,
        "转增比例": 3,
    })
    assert row["cash_dividend_per_share"] == Decimal("0.25")
    assert row["bonus_share_ratio"] == Decimal("0.12")
    assert row["transfer_share_ratio"] == Decimal("0.3")
    assert row["action_type"] == "combined"
    assert row["announcement_date"] == date(2025, 6, 1)
    assert row["implementation_announcement_date"] == date(2025, 6, 1)
    assert row["share_credit_date"] == date(2025, 6, 11)
    assert row["ex_date"] == date(2025, 6, 10)
    assert row["currency"] == "CNY"
    assert row["source_record_id"].startswith("akshare-cninfo:")


def test_baostock_per_share_values_are_not_scaled_again():
    row = map_baostock_dividend_row("600000.SH", {
        "dividPlanDate": "2025-06-01",
        "dividPlanAnnounceDate": "2025-05-01",
        "dividStockMarketDate": "2025-06-11",
        "dividRegistDate": "2025-06-09",
        "dividOperateDate": "2025-06-10",
        "dividPayDate": "2025-06-10",
        "dividCashPsBeforeTax": "0.25",
        "dividStocksPs": "0.12",
        "dividReserveToStockPs": "0.30",
    })
    assert row["cash_dividend_per_share"] == Decimal("0.25")
    assert row["bonus_share_ratio"] == Decimal("0.12")
    assert row["transfer_share_ratio"] == Decimal("0.30")
    assert row["action_type"] == "combined"
    assert row["plan_announcement_date"] == date(2025, 5, 1)
    assert row["implementation_announcement_date"] == date(2025, 6, 1)
    assert row["bonus_share_listing_date"] == date(2025, 6, 11)
    assert row["ex_date"] == date(2025, 6, 10)


def test_mapping_envelopes_preserve_source_record_identity():
    ak_rows = map_akshare_cninfo_dividend_rows([{
        "security_code": "600000.SH",
        "source_payload": {"派息比例": 1, "除权日": "2025-06-10"},
    }])
    bs_rows = map_baostock_dividend_rows([{
        "security_code": "600000.SH",
        "dividOperateDate": "2025-06-10",
        "dividCashPsBeforeTax": "0.1",
    }])
    assert ak_rows[0]["source_record_id"]
    assert bs_rows[0]["source_record_id"]
    assert ak_rows[0]["cash_dividend_per_share"] == Decimal("0.1")
    assert bs_rows[0]["cash_dividend_per_share"] == Decimal("0.1")


def test_missing_source_values_remain_null_not_zero():
    row = map_akshare_cninfo_dividend_row("600000.SH", {
        "实施方案公告日期": "2025-06-01",
        "分红类型": "年度分红",
    })
    assert row["cash_dividend_per_share"] is None
    assert row["bonus_share_ratio"] is None
    assert row["transfer_share_ratio"] is None
    assert row["ex_date"] is None
    assert row["action_type"] == "unknown"


def test_announcement_without_ex_date_is_normalized_but_not_used_for_factors():
    mapped = map_akshare_cninfo_dividend_row("600000.SH", {
        "实施方案公告日期": "2025-06-01",
        "派息比例": "1.0",
    })
    rows = normalize_corporate_actions(
        [mapped], source="akshare", collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    )
    assert rows[0]["ex_date"] is None
    assert rows[0]["cash_dividend_per_share"] == Decimal("0.1")
    assert rows[0]["currency"] == "CNY"
    with pytest.raises(ValueError, match="without ex_date"):
        calculate_adjustment_factors(rows, previous_closes={})


def test_malformed_or_negative_provider_ratios_are_rejected():
    with pytest.raises(ValueError, match="numeric"):
        map_akshare_cninfo_dividend_row("600000.SH", {"派息比例": "N/A"})
    with pytest.raises(ValueError, match="non-negative"):
        map_baostock_dividend_row("600000.SH", {"dividStocksPs": "-0.1"})


def test_source_revision_fingerprint_is_deterministic_and_changes_with_payload():
    a = map_akshare_cninfo_dividend_row("600000.SH", {"派息比例": 1, "除权日": "2025-06-10"})
    b = map_akshare_cninfo_dividend_row("600000.SH", {"除权日": "2025-06-10", "派息比例": 1})
    c = map_akshare_cninfo_dividend_row("600000.SH", {"派息比例": 2, "除权日": "2025-06-10"})
    assert a["revision_id"] == b["revision_id"]
    assert a["revision_id"] != c["revision_id"]



def test_akshare_raw_to_normalized_arrow_dataset_pipeline(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    registry = root / "configs/schemas/registry.yaml"
    validator = QualityValidator(registry, root / "configs/quality/rules.yaml")
    source_rows = [{
        "security_code": "600000.SH",
        "source_endpoint": "stock_dividend_cninfo",
        "source_payload": {
            "实施方案公告日期": "2025-06-01",
            "股权登记日": "2025-06-09",
            "除权日": "2025-06-10",
            "派息日": "2025-06-10",
            "股份到账日": "2025-06-11",
            "派息比例": 1.0,
            "送股比例": 0.5,
            "转增比例": 0,
        },
    }]
    raw_rows = prepare_corporate_actions_raw_rows("akshare", source_rows, collected_at=NOW)
    raw_table, raw_report = build_dataset_table(
        raw_rows, dataset_name="corporate_actions_raw", registry_path=registry,
        validator=validator, run_id="ca-raw-test",
    )
    assert raw_report.passed and raw_table.num_rows == 1
    normalized = normalize_corporate_action_source_rows(
        "akshare", source_rows, collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    )
    table, report = build_dataset_table(
        normalized, dataset_name="corporate_actions", registry_path=registry,
        validator=validator, run_id="ca-normalized-test",
    )
    assert report.passed and table.num_rows == 1
    assert table.column("cash_dividend_per_share")[0].as_py() == Decimal("0.1")
    assert table.column("bonus_share_ratio")[0].as_py() == Decimal("0.05")
    assert table.column("currency")[0].as_py() == "CNY"
    assert table.column("share_credit_date")[0].as_py() == date(2025, 6, 11)

    data_root = tmp_path / "data"
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        raw_manifest, raw_manifest_path = publish_dataset(
            raw_table, dataset_name="corporate_actions_raw",
            path=data_root / "raw/corporate_actions_raw/sample.parquet",
            data_root=data_root, manifest_root=tmp_path / "manifests",
            catalog=catalog, source_id="akshare", run_id="ca-raw-test",
            dataset_version="1.0.0", schema_registry_path=registry,
            code_version="test", quality_report=raw_report,
        )
        normalized_manifest, normalized_manifest_path = publish_dataset(
            table, dataset_name="corporate_actions",
            path=data_root / "normalized/corporate_actions/sample.parquet",
            data_root=data_root, manifest_root=tmp_path / "manifests",
            catalog=catalog, source_id="akshare", run_id="ca-normalized-test",
            dataset_version="1.0.0", schema_registry_path=registry,
            code_version="test", quality_report=report,
            min_date=date(2025, 6, 10), max_date=date(2025, 6, 10),
        )
        assert raw_manifest.layer == "RAW" and raw_manifest.row_count == 1
        assert normalized_manifest.layer == "NORMALIZED" and normalized_manifest.row_count == 1
        assert raw_manifest_path.exists() and normalized_manifest_path.exists()
        assert len(catalog.list_manifests("corporate_actions_raw")) == 1
        assert len(catalog.list_manifests("corporate_actions")) == 1


def test_tqcenter_type_one_maps_documented_per_ten_fields_and_keeps_raw():
    provider_row = {
        "security_code": "600000.SH",
        "ex_date": "2025-06-10",
        "source_payload": {
            "Date": "2025-06-10", "Type": 1, "Bonus": 6.0,
            "AllotPrice": 5.5, "ShareBonus": 4.0, "Allotment": 2.0,
        },
    }
    raw = prepare_corporate_actions_raw_rows("tqcenter", [provider_row], collected_at=NOW)
    assert raw[0]["source"] == "tqcenter"
    assert '"Bonus":6.0' in raw[0]["source_payload_json"]

    mapped = map_tqcenter_dividend_row("600000.SH", provider_row["source_payload"])
    assert mapped["cash_dividend_per_share"] == Decimal("0.6")
    assert mapped["share_bonus_ratio"] == Decimal("0.4")
    assert mapped["rights_issue_ratio"] == Decimal("0.2")
    assert mapped["rights_issue_price"] == Decimal("5.5")
    normalized = normalize_corporate_action_source_rows(
        "tqcenter", [provider_row], collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    )
    assert normalized[0]["share_bonus_ratio"] == Decimal("0.4")


def test_tqcenter_expansion_and_restatement_types_remain_raw_only():
    rows = [
        {"security_code": "600000.SH", "source_payload": {"Date": "2025-06-10", "Type": 11, "Bonus": 0}},
        {"security_code": "600000.SH", "source_payload": {"Date": "2025-06-11", "Type": 15, "Bonus": 0}},
    ]
    assert normalize_corporate_action_source_rows(
        "tqcenter", rows, collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    ) == []



def test_batch_publisher_publishes_raw_and_normalized_with_manifest_lineage(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        result = publish_corporate_action_batch(
            "akshare",
            [{
                "security_code": "600000.SH",
                "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {
                    "实施方案公告日期": "2025-06-01",
                    "除权日": "2025-06-10",
                    "派息比例": 1.0,
                },
            }],
            collected_at=NOW, start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31), run_id="ca-batch",
            data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        assert result["status"] == "raw_and_normalized_published"
        assert result["raw_manifest"].layer == "RAW"
        assert result["normalized_manifest"].layer == "NORMALIZED"
        assert result["normalized_manifest"].parent_manifest_ids == (
            result["raw_manifest"].manifest_id,
        )
        assert result["normalized_manifest"].parameters["mapping_version"] == "1.1.0"
        assert result["raw_manifest_path"].exists()
        assert result["normalized_manifest_path"].exists()


def test_batch_publisher_keeps_unverified_tqcenter_in_raw_only(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        result = publish_corporate_action_batch(
            "tqcenter",
            [{
                "security_code": "600000.SH",
                "source_payload": {"Date": "2025-06-10", "Type": 11, "Bonus": 5.0},
            }],
            collected_at=NOW, start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31), run_id="tq-ca-batch",
            data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        assert result["status"] == "raw_only_unmapped_tqcenter_types"
        assert result["raw_manifest"].layer == "RAW"
        assert result["normalized_manifest"] is None
        assert result["raw_manifest_path"].exists()



def _source_action(source, cash, *, source_record_id):
    return {
        "security_code": "600000.SH",
        "source": source,
        "source_record_id": source_record_id,
        "announcement_date": date(2025, 6, 1),
        "record_date": date(2025, 6, 9),
        "ex_date": date(2025, 6, 10),
        "pay_date": date(2025, 6, 10),
        "cash_dividend_per_share": Decimal(str(cash)),
        "bonus_share_ratio": Decimal("0.12"),
        "transfer_share_ratio": Decimal("0.3"),
        "rights_issue_ratio": None,
        "rights_issue_price": None,
    }


def test_cross_source_comparison_reports_match_and_conflict_without_merging():
    matched = compare_corporate_action_sources([
        _source_action("akshare", "0.25", source_record_id="ak-1"),
        _source_action("baostock", "0.25", source_record_id="bs-1"),
    ])
    assert matched["counts"]["matched"] == 1
    assert matched["events"][0]["status"] == "matched"

    conflict = compare_corporate_action_sources([
        _source_action("akshare", "0.25", source_record_id="ak-1"),
        _source_action("baostock", "0.26", source_record_id="bs-1"),
    ])
    assert conflict["counts"]["conflict"] == 1
    assert conflict["events"][0]["conflicts"][0]["field"] == "cash_dividend_per_share"


def test_cross_source_comparison_flags_partial_and_ambiguous_records():
    left = _source_action("akshare", "0.25", source_record_id="ak-1")
    right = _source_action("baostock", "0.25", source_record_id="bs-1")
    right["bonus_share_ratio"] = None
    partial = compare_corporate_action_sources([left, right])
    assert partial["counts"]["partial_match"] == 1

    ambiguous = compare_corporate_action_sources([
        left, right, {**right, "source_record_id": "bs-2"}
    ])
    assert ambiguous["counts"]["ambiguous_multiple_rows"] == 1

    undated = compare_corporate_action_sources([
        {**left, "ex_date": None}, right
    ])
    assert undated["unmatched_no_ex_date"] == 1



def test_tqcenter_batch_publishes_type_one_and_keeps_other_types_raw(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    rows = [
        {
            "security_code": "600000.SH",
            "source_payload": {
                "Date": "2025-06-10", "Type": 1, "Bonus": 6.0,
                "AllotPrice": 0, "ShareBonus": 4.0, "Allotment": 0,
            },
        },
        {
            "security_code": "600000.SH",
            "source_payload": {
                "Date": "2025-06-11", "Type": 11, "Bonus": 0,
                "AllotPrice": 0, "ShareBonus": 0, "Allotment": 0,
            },
        },
    ]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        result = publish_corporate_action_batch(
            "tqcenter", rows, collected_at=NOW,
            start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
            run_id="tq-ca-mixed", data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        assert result["status"] == "raw_and_normalized_partial_tqcenter_type1_only"
        assert result["raw_manifest"].row_count == 2
        assert result["normalized_manifest"].row_count == 1
        assert result["unmapped_raw_row_count"] == 1
        assert result["normalized_manifest"].parameters["mapping_version"] == "1.1.0"



def test_tqcenter_rejects_non_integral_type_code():
    with pytest.raises(ValueError, match="Type must be an integer"):
        map_tqcenter_dividend_row(
            "600000.SH", {"Date": "2025-06-10", "Type": 1.5, "Bonus": 5.0}
        )



def test_batch_publisher_is_idempotent_and_appends_source_revisions(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    base_record = {
        "security_code": "600000.SH",
        "source_endpoint": "stock_dividend_cninfo",
        "source_payload": {
            "实施方案公告日期": "2025-06-01",
            "除权日": "2025-06-10",
            "派息比例": 1.0,
        },
    }
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        args = {
            "source": "akshare",
            "collected_at": NOW,
            "start_date": date(2025, 1, 1),
            "end_date": date(2025, 12, 31),
            "data_root": str(tmp_path / "data"),
            "manifest_root": str(tmp_path / "manifests"),
            "catalog": catalog,
            "schema_registry_path": str(root / "configs/schemas/registry.yaml"),
            "quality_rules_path": str(root / "configs/quality/rules.yaml"),
            "code_version": "test",
        }
        first = publish_corporate_action_batch(
            records=[base_record], run_id="ca-idem-1", **args
        )
        second = publish_corporate_action_batch(
            records=[base_record], run_id="ca-idem-2", **args
        )
        assert first["normalized_manifest"] is not None
        assert second["status"] == "raw_published_no_new_normalized_rows"
        assert second["duplicates_skipped"] == 1
        assert len(catalog.list_manifests("corporate_actions")) == 1
        assert len(catalog.list_manifests("corporate_actions_raw")) == 2

        revised = {
            **base_record,
            "source_payload": {
                **base_record["source_payload"],
                "派息比例": 2.0,
            },
        }
        third = publish_corporate_action_batch(
            records=[revised], run_id="ca-idem-3", **args
        )
        assert third["normalized_manifest"] is not None
        assert len(catalog.list_manifests("corporate_actions")) == 2



def test_collect_and_publish_dispatches_each_source_and_bao_stock_years(monkeypatch):
    import ashare_data.corporate_actions_mapping as mapping
    import ashare_data.collection.corporate_actions as adapters

    calls = []
    def fake_publish(source, records, **kwargs):
        return {"source": source, "records": list(records), "publish_kwargs": kwargs}

    monkeypatch.setattr(mapping, "publish_corporate_action_batch", fake_publish)

    class FakeAKCollector:
        def collect(self, request):
            calls.append(("akshare", request.security_codes, request.run_id))
            return [{"security_code": code, "source_endpoint": "stock_dividend_cninfo",
                     "source_payload": {"派息比例": 1}} for code in request.security_codes]

    class FakeBaoCollector:
        def collect(self, request):
            calls.append(("baostock", request.parameters["year"], request.security_codes))
            return [{"security_code": code, "dividCashPsBeforeTax": "0.1"}
                    for code in request.security_codes]

    class FakeTQCollector:
        def __init__(self, get_divid_factors):
            self.get_divid_factors = get_divid_factors
        def collect(self, request):
            calls.append(("tqcenter", request.start_date, request.end_date, request.security_codes))
            return [{"security_code": code, "source_payload": {"Type": 1}}
                    for code in request.security_codes]

    monkeypatch.setattr(adapters, "AKShareDividendHistoryCollector", FakeAKCollector)
    monkeypatch.setattr(adapters, "BaoStockDividendYearCollector", FakeBaoCollector)
    monkeypatch.setattr(adapters, "TQCenterDividendCollector", FakeTQCollector)

    common = {
        "collected_at": NOW, "start_date": date(2024, 1, 1),
        "end_date": date(2025, 12, 31), "run_id": "collect-batch",
        "security_codes": ["600000.SH", "000001.SZ"], "publish_options": {},
    }
    ak = collect_and_publish_corporate_actions("akshare", **common)
    assert ak["source"] == "akshare" and len(ak["records"]) == 2

    bs = collect_and_publish_corporate_actions("baostock", **common)
    assert bs["source"] == "baostock" and len(bs["records"]) == 4
    assert [call[1] for call in calls if call[0] == "baostock"] == [2024, 2025]

    tq = collect_and_publish_corporate_actions(
        "tqcenter", **common, tq_get_divid_factors=lambda *_: []
    )
    assert tq["source"] == "tqcenter" and len(tq["records"]) == 2


def test_collect_and_publish_returns_no_source_rows_without_publishing(monkeypatch):
    import ashare_data.corporate_actions_mapping as mapping
    import ashare_data.collection.corporate_actions as adapters

    class EmptyCollector:
        def collect(self, request):
            return []

    monkeypatch.setattr(adapters, "AKShareDividendHistoryCollector", EmptyCollector)
    monkeypatch.setattr(
        mapping, "publish_corporate_action_batch",
        lambda *_args, **_kwargs: pytest.fail("must not publish an empty batch"),
    )
    result = collect_and_publish_corporate_actions(
        "akshare", ["600000.SH"], collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
        run_id="collect-empty", publish_options={},
    )
    assert result["status"] == "no_source_rows"



def test_full_history_and_annual_sources_filter_normalized_rows_to_exact_window():
    ak_records = [
        {"security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
         "source_payload": {"除权日": "2024-06-01", "派息比例": 1}},
        {"security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
         "source_payload": {"除权日": "2025-06-01", "派息比例": 1}},
        {"security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
         "source_payload": {"实施方案公告日期": "2025-07-01", "派息比例": 1}},
    ]
    ak_normalized = normalize_corporate_action_source_rows(
        "akshare", ak_records, collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    )
    assert len(ak_normalized) == 2
    assert {row["ex_date"] for row in ak_normalized} == {date(2025, 6, 1), None}

    bs_records = [
        {"security_code": "600000.SH", "dividOperateDate": "2024-06-01",
         "dividCashPsBeforeTax": "0.1"},
        {"security_code": "600000.SH", "dividOperateDate": "2025-06-01",
         "dividCashPsBeforeTax": "0.1"},
    ]
    bs_normalized = normalize_corporate_action_source_rows(
        "baostock", bs_records, collected_at=NOW,
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
    )
    assert len(bs_normalized) == 1
    assert bs_normalized[0]["ex_date"] == date(2025, 6, 1)


def test_cross_source_reconciliation_emits_one_canonical_fact_with_lineage():
    ak = map_akshare_cninfo_dividend_row("600000.SH", {
        "实施方案公告日期": "2025-06-01", "股权登记日": "2025-06-09",
        "除权日": "2025-06-10", "派息比例": 2.5, "送股比例": 1.2,
    })
    bs = map_baostock_dividend_row("600000.SH", {
        "dividPlanDate": "2025-06-01", "dividRegistDate": "2025-06-09",
        "dividOperateDate": "2025-06-10", "dividCashPsBeforeTax": "0.25",
        "dividStocksPs": "0.12",
    })
    ak["source"] = "akshare"
    bs["source"] = "baostock"
    result = reconcile_corporate_action_facts([ak, bs], source_priority={
        "tqcenter": 1, "akshare": 2, "baostock": 3,
    })
    assert result["source_observation_count"] == 2
    assert result["canonical_event_count"] == 1
    fact = result["canonical_records"][0]
    assert fact["cash_dividend_per_share"] == Decimal("0.25")
    assert fact["bonus_share_ratio"] == Decimal("0.12")
    assert fact["source"] == "akshare"
    assert fact["source_ids_json"] == '["akshare", "baostock"]'
    assert fact["reconciliation_status"] == "multi_source_confirmed"
    assert fact["action_id"].startswith("ca:")
    assert result["conflicts"] == []


def test_cross_source_reconciliation_quarantines_conflicting_values():
    ak = map_akshare_cninfo_dividend_row("600000.SH", {
        "除权日": "2025-06-10", "派息比例": 2.5,
    })
    bs = map_baostock_dividend_row("600000.SH", {
        "dividOperateDate": "2025-06-10", "dividCashPsBeforeTax": "0.30",
    })
    ak["source"] = "akshare"
    bs["source"] = "baostock"
    result = reconcile_corporate_action_facts([ak, bs])
    assert result["canonical_records"] == []
    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["status"] == "field_conflict"
    assert result["conflicts"][0]["conflicts"][0]["field"] == "cash_dividend_per_share"


def test_multi_source_normalization_returns_one_schema_ready_fact():
    sources = {
        "akshare": [{
            "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
            "source_payload": {
                "实施方案公告日期": "2025-06-01", "股权登记日": "2025-06-09",
                "除权日": "2025-06-10", "派息比例": 2.5,
            },
        }],
        "baostock": [{
            "security_code": "600000.SH", "dividPlanDate": "2025-06-01",
            "dividRegistDate": "2025-06-09", "dividOperateDate": "2025-06-10",
            "dividCashPsBeforeTax": "0.25",
        }],
    }
    result = normalize_reconciled_corporate_action_sources(
        sources, collected_at=NOW, start_date=date(2025, 1, 1),
        end_date=date(2025, 12, 31),
    )
    assert result["raw_observation_count"] == 2
    assert result["mapped_observation_count"] == 2
    assert len(result["canonical_records"]) == 1
    fact = result["canonical_records"][0]
    assert fact["source"] == "reconciled"
    assert fact["source_ids_json"] == '["akshare", "baostock"]'
    assert fact["reconciliation_status"] == "multi_source_confirmed"
    assert fact["cash_dividend_per_share"] == Decimal("0.25")
    assert fact["action_id"].startswith("ca:")
    assert result["conflicts"] == []


def test_reconciled_publisher_writes_source_raw_and_one_normalized_dataset(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    sources = {
        "akshare": [{
            "security_code": "600000.SH",
            "source_endpoint": "stock_dividend_cninfo",
            "source_payload": {
                "实施方案公告日期": "2025-06-01", "股权登记日": "2025-06-09",
                "除权日": "2025-06-10", "派息比例": 2.5,
            },
        }],
        "baostock": [{
            "security_code": "600000.SH", "dividPlanDate": "2025-06-01",
            "dividRegistDate": "2025-06-09", "dividOperateDate": "2025-06-10",
            "dividCashPsBeforeTax": "0.25",
        }],
    }
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        result = publish_reconciled_corporate_action_batch(
            sources, collected_at=NOW, start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31), run_id="ca-multi-source",
            data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test", source_priority={"akshare": 1, "baostock": 2},
        )
        assert result["status"] == "canonical_published"
        assert len(result["raw_manifests"]) == 2
        assert result["normalized_manifest"].row_count == 1
        assert result["normalized_manifest"].source_id is None
        assert len(result["normalized_manifest"].parent_manifest_ids) == 2
        assert len(catalog.list_manifests("corporate_actions_raw")) == 2
        assert len(catalog.list_manifests("corporate_actions")) == 1
        normalized = catalog.list_manifests("corporate_actions")[0]
        file_record = catalog.list_files(normalized["manifest_id"])[0]
        import json
        import pyarrow.parquet as pq
        canonical_rows = pq.read_table(
            tmp_path / "data" / file_record["file_path"]
        ).to_pylist()
        assert len(canonical_rows) == 1
        assert set(json.loads(canonical_rows[0]["source_ids_json"])) == {
            "akshare", "baostock"
        }
        assert len(json.loads(canonical_rows[0]["source_record_ids_json"])) == 2


def test_application_pipeline_abstraction_normalizes_a_multi_source_batch():
    from ashare_data.corporate_actions_pipeline import (
        CorporateActionBatch, CorporateActionReconciliationPipeline,
    )
    batch = CorporateActionBatch({
        "akshare": [{
            "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
            "source_payload": {"除权日": "2025-06-10", "派息比例": 2.5},
        }],
        "baostock": [{
            "security_code": "600000.SH", "dividOperateDate": "2025-06-10",
            "dividCashPsBeforeTax": "0.25",
        }],
    })
    pipeline = CorporateActionReconciliationPipeline(
        source_priority={"akshare": 1, "baostock": 2}
    )
    result = pipeline.normalize(
        batch, collected_at=NOW, start_date=date(2025, 1, 1),
        end_date=date(2025, 12, 31),
    )
    assert batch.observation_count == 2
    assert batch.sources == ("akshare", "baostock")
    assert len(result["canonical_records"]) == 1
    assert result["canonical_records"][0]["reconciliation_status"] == "multi_source_confirmed"


def test_later_disjoint_source_conflict_is_quarantined_against_current_snapshot(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        options = {
            "collected_at": NOW, "start_date": date(2025, 1, 1),
            "end_date": date(2025, 12, 31),
            "data_root": str(tmp_path / "data"),
            "manifest_root": str(tmp_path / "manifests"), "catalog": catalog,
            "schema_registry_path": str(root / "configs/schemas/registry.yaml"),
            "quality_rules_path": str(root / "configs/quality/rules.yaml"),
            "code_version": "test",
        }
        first = publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {"除权日": "2025-06-10", "派息比例": 2.5},
            }]}, run_id="snapshot-ak", **options,
        )
        assert first["normalized_manifest"].row_count == 1
        second = publish_reconciled_corporate_action_batch(
            {"baostock": [{
                "security_code": "600000.SH", "dividOperateDate": "2025-06-10",
                "dividCashPsBeforeTax": "0.30",
            }]}, run_id="snapshot-bs", **options,
        )
        assert second["normalized_manifest"] is None
        assert any(item["status"] == "conflict_with_existing_snapshot"
                   for item in second["conflicts"])
        assert second["quarantine_manifest"].row_count == 1
        assert second["quarantined_conflict_count"] == 1
        assert len(catalog.list_manifests("corporate_actions")) == 1
        assert len(catalog.list_manifests("corporate_actions_quarantine")) == 1


def test_pipeline_collects_all_registered_source_adapters_into_one_batch():
    from ashare_data.corporate_actions_pipeline import CorporateActionReconciliationPipeline

    class Adapter:
        def __init__(self, source_id):
            self.source_id = source_id
        def collect(self, security_codes, *, start_date, end_date, run_id):
            return [{"security_code": security_codes[0], "source_run_id": run_id}]

    pipeline = CorporateActionReconciliationPipeline()
    batch = pipeline.collect(
        {"akshare": Adapter("akshare"), "baostock": Adapter("baostock")},
        ["600000.SH"], start_date=date(2025, 1, 1),
        end_date=date(2025, 12, 31), run_id="all-sources",
    )
    assert batch.sources == ("akshare", "baostock")
    assert batch.observation_count == 2
    assert batch.records_by_source["akshare"][0]["source_run_id"] == "all-sources-akshare"


def test_pipeline_default_adapters_include_akshare_baostock_and_optional_tqcenter():
    from ashare_data.corporate_actions_pipeline import (
        CorporateActionReconciliationPipeline, TQCenterCorporateActionAdapter,
    )
    adapters = CorporateActionReconciliationPipeline.default_adapters()
    assert set(adapters) == {"akshare", "baostock"}
    with_tq = CorporateActionReconciliationPipeline.default_adapters(
        tq_get_divid_factors=lambda *_args: [],
    )
    assert set(with_tq) == {"akshare", "baostock", "tqcenter"}
    assert isinstance(with_tq["tqcenter"], TQCenterCorporateActionAdapter)

def test_pipeline_collect_and_publish_runs_all_sources_into_one_snapshot(tmp_path):
    from ashare_data.corporate_actions_pipeline import CorporateActionReconciliationPipeline

    root = __import__("pathlib").Path(__file__).resolve().parents[2]

    class Adapter:
        def __init__(self, source_id, row):
            self.source_id = source_id
            self.row = row

        def collect(self, security_codes, *, start_date, end_date, run_id):
            return [self.row]

    from ashare_data.corporate_actions_pipeline import TQCenterCorporateActionAdapter

    tq_adapter = TQCenterCorporateActionAdapter(
        lambda code, start, end: [{
            "Date": "2025-06-10", "Type": 1, "Bonus": "2.5",
            "ShareBonus": "0", "Allotment": "0", "AllotPrice": "0",
        }]
    )
    adapters = {
        "akshare": Adapter("akshare", {
            "security_code": "600000.SH",
            "source_endpoint": "stock_dividend_cninfo",
            "source_payload": {
                "实施方案公告日期": "2025-06-01", "股权登记日": "2025-06-09",
                "除权日": "2025-06-10", "派息比例": 2.5,
            },
        }),
        "baostock": Adapter("baostock", {
            "security_code": "600000.SH", "dividPlanDate": "2025-06-01",
            "dividRegistDate": "2025-06-09", "dividOperateDate": "2025-06-10",
            "dividCashPsBeforeTax": "0.25",
        }),
        "tqcenter": tq_adapter,
    }
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        pipeline = CorporateActionReconciliationPipeline(
            source_priority={"akshare": 1, "baostock": 2, "tqcenter": 3}
        )
        result = pipeline.collect_and_publish(
            adapters, ["600000.SH"], start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31), collected_at=NOW,
            run_id="production-multi-source",
            publish_options={
                "data_root": str(tmp_path / "data"),
                "manifest_root": str(tmp_path / "manifests"),
                "catalog": catalog,
                "schema_registry_path": str(root / "configs/schemas/registry.yaml"),
                "quality_rules_path": str(root / "configs/quality/rules.yaml"),
                "code_version": "test",
            },
        )
        assert result["status"] == "canonical_published"
        assert result["collected_sources"] == ["akshare", "baostock", "tqcenter"]
        assert result["security_count"] == 1
        assert result["source_observation_count"] == 3
        assert result["canonical_event_count"] == 1
        assert result["normalized_manifest"].row_count == 1
        assert result["normalized_manifest"].source_id is None
        assert len(catalog.list_manifests("corporate_actions_raw")) == 3
        assert len(catalog.list_manifests("corporate_actions")) == 1


def test_pipeline_collect_and_publish_empty_batch_does_not_create_manifests():
    from ashare_data.corporate_actions_pipeline import CorporateActionReconciliationPipeline

    class EmptyAdapter:
        source_id = "akshare"

        def collect(self, security_codes, *, start_date, end_date, run_id):
            return []

    result = CorporateActionReconciliationPipeline().collect_and_publish(
        {"akshare": EmptyAdapter()}, ["600000.SH"],
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
        collected_at=NOW, run_id="empty-batch", publish_options={},
    )
    assert result["status"] == "no_source_rows"
    assert result["normalized_manifest"] is None
    assert result["source_observation_count"] == 0

def test_reconciliation_keeps_same_security_ex_date_ambiguous_instead_of_merging():
    first = _source_action("akshare", "0.25", source_record_id="ak-1")
    second = _source_action("akshare", "0.30", source_record_id="ak-2")
    result = reconcile_corporate_action_facts([first, second])
    assert result["canonical_records"] == []
    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["status"] == "ambiguous_same_source"

def test_adjustment_factor_publisher_consumes_only_latest_canonical_snapshot(tmp_path):
    from ashare_data.corporate_actions_mapping import (
        publish_corporate_action_adjustment_factors,
    )

    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        canonical = publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH",
                "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {
                    "实施方案公告日期": "2025-06-01",
                    "除权日": "2025-06-10",
                    "派息比例": 2.5,
                },
            }]},
            collected_at=NOW, start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31), run_id="factor-canonical-input",
            data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        import pyarrow as pa
        import pyarrow.parquet as pq
        daily_manifest, _ = _publish_stock_daily_fixture(catalog, tmp_path, [
            {"security_code": "600000.SH", "trade_date": date(2025, 6, 6), "close": 9.8},
            {"security_code": "600000.SH", "trade_date": date(2025, 6, 9), "close": 10.2},
            {"security_code": "600000.SH", "trade_date": date(2025, 6, 10), "close": 9.95},
        ], "factor-canonical-daily")
        result = publish_corporate_action_adjustment_factors(
            None,
            collected_at=NOW, run_id="factor-derived",
            data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        assert result["status"] == "adjustment_factors_published"
        assert result["factor_count"] == 1
        assert result["parent_manifest_id"] == canonical["normalized_manifest"].manifest_id
        assert set(catalog.lineage(result["manifest"].manifest_id)) == {
            canonical["normalized_manifest"].manifest_id,
            daily_manifest.manifest_id,
        }
        factor_files = catalog.list_files(result["manifest"].manifest_id)
        factor_parquet_files = [
            item for item in factor_files if item["file_path"].endswith(".parquet")
        ]
        assert len(factor_parquet_files) == 1
        factor_rows = pq.read_table(
            tmp_path / "data" / factor_parquet_files[0]["file_path"]
        ).to_pylist()
        assert len(factor_rows) == 1
        assert factor_rows[0]["previous_close"] == Decimal("10.2000000000")
        assert factor_rows[0]["theoretical_ex_price"] == Decimal("9.9500000000")
        assert factor_rows[0]["adjustment_factor"] == (
            Decimal("10.2") / Decimal("9.95")
        ).quantize(Decimal("0.0000000001"))
        assert factor_rows[0]["source_action_ids"]

def test_load_previous_closes_from_parquet_uses_prior_trading_session(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from ashare_data.corporate_actions_mapping import load_previous_closes_from_parquet

    root = tmp_path / "normalized" / "market" / "stock_daily" / "year=2025"
    root.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([
        {"security_code": "600000.SH", "trade_date": date(2025, 6, 6), "close": 9.8},
        {"security_code": "600000.SH", "trade_date": date(2025, 6, 9), "close": 10.2},
        {"security_code": "600000.SH", "trade_date": date(2025, 6, 10), "close": 9.95},
    ]), root / "part.parquet")
    closes = load_previous_closes_from_parquet(tmp_path, [{
        "security_code": "600000.SH", "ex_date": date(2025, 6, 10),
    }])
    assert closes == {("600000.SH", date(2025, 6, 10)): Decimal("10.2")}

def test_cross_source_same_ex_date_without_shared_identity_or_economics_is_quarantined():
    ak = map_akshare_cninfo_dividend_row("600000.SH", {
        "除权日": "2025-06-10", "派息比例": 2.5,
    })
    bs = map_baostock_dividend_row("600000.SH", {
        "dividOperateDate": "2025-06-10", "dividStocksPs": "0.12",
    })
    ak["source"] = "akshare"
    bs["source"] = "baostock"
    result = reconcile_corporate_action_facts([ak, bs])
    assert result["canonical_records"] == []
    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["status"] == "insufficient_overlap"

def test_reconciliation_does_not_double_count_tqcenter_aggregate_share_bonus():
    ak = map_akshare_cninfo_dividend_row("600000.SH", {
        "除权日": "2025-06-10", "送股比例": 1.2, "转增比例": 1.8,
    })
    tq = map_tqcenter_dividend_row("600000.SH", {
        "Date": "2025-06-10", "Type": 1, "ShareBonus": 3.0,
    })
    ak["source"] = "akshare"
    tq["source"] = "tqcenter"
    result = reconcile_corporate_action_facts([ak, tq])
    assert len(result["canonical_records"]) == 1
    fact = result["canonical_records"][0]
    assert fact["bonus_share_ratio"] == Decimal("0.12")
    assert fact["transfer_share_ratio"] == Decimal("0.18")
    assert fact["share_bonus_ratio"] is None
    assert fact["action_type"] == "combined"
    assert result["conflicts"] == []

def test_snapshot_enrichment_preserves_all_source_record_lineage(tmp_path):
    import json
    import pyarrow.parquet as pq

    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        options = {
            "collected_at": NOW, "start_date": date(2025, 1, 1),
            "end_date": date(2025, 12, 31),
            "data_root": str(tmp_path / "data"),
            "manifest_root": str(tmp_path / "manifests"), "catalog": catalog,
            "schema_registry_path": str(root / "configs/schemas/registry.yaml"),
            "quality_rules_path": str(root / "configs/quality/rules.yaml"),
            "code_version": "test",
        }
        publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH",
                "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {
                    "实施方案公告日期": "2025-06-01",
                    "除权日": "2025-06-10", "派息比例": 2.5,
                },
            }]}, run_id="lineage-ak", **options,
        )
        enriched = publish_reconciled_corporate_action_batch(
            {"baostock": [{
                "security_code": "600000.SH",
                "dividPlanDate": "2025-06-01",
                "dividOperateDate": "2025-06-10",
                "dividCashPsBeforeTax": "0.25",
            }]}, run_id="lineage-bs", **options,
        )
        assert enriched["normalized_manifest"] is not None, {
            "status": enriched.get("status"),
            "canonical_event_count": enriched.get("canonical_event_count"),
            "conflicts": enriched.get("conflicts"),
            "changed_event_count": enriched.get("changed_event_count"),
            "unchanged_event_count": enriched.get("unchanged_event_count"),
        }
        latest = catalog.list_manifests("corporate_actions")[0]
        file_record = catalog.list_files(latest["manifest_id"])[0]
        rows = pq.read_table(tmp_path / "data" / file_record["file_path"]).to_pylist()
        assert len(rows) == 1
        row = rows[0]
        assert json.loads(row["source_ids_json"]) == ["akshare", "baostock"]
        assert len(json.loads(row["source_record_ids_json"])) == 2
        assert row["reconciliation_status"] == "multi_source_confirmed"



def test_adjustment_factor_publication_is_content_idempotent_across_run_ids(tmp_path):
    from ashare_data.corporate_actions_mapping import publish_corporate_action_adjustment_factors
    import pyarrow as pa
    import pyarrow.parquet as pq

    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(load_source_registry(root / "configs/sources/registry.yaml"))
        canonical = publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {"实施方案公告日期": "2025-06-01", "除权日": "2025-06-10", "派息比例": 2.5},
            }]},
            collected_at=NOW, start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
            run_id="factor-idempotent-input", data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"), code_version="test",
        )
        _publish_stock_daily_fixture(catalog, tmp_path, [
            {"security_code": "600000.SH", "trade_date": date(2025, 6, 9), "close": 10.2},
        ], "factor-idempotent-daily")
        kwargs = dict(
            previous_closes=None, collected_at=NOW, data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"), code_version="test",
        )
        first = publish_corporate_action_adjustment_factors(run_id="factor-idempotent-one", **kwargs)
        second = publish_corporate_action_adjustment_factors(run_id="factor-idempotent-retry", **kwargs)
        assert first["status"] == "adjustment_factors_published"
        assert second["status"] == "already_published"
        assert second["parent_manifest_id"] == canonical["normalized_manifest"].manifest_id
        assert second["existing_manifest_id"] == first["manifest"].manifest_id
        assert len(catalog.list_manifests("adjustment_factors")) == 1


def test_adjustment_factor_publisher_rejects_missing_previous_close_without_publishing(tmp_path):
    from ashare_data.corporate_actions_mapping import publish_corporate_action_adjustment_factors

    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(load_source_registry(root / "configs/sources/registry.yaml"))
        publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {"实施方案公告日期": "2025-06-01", "除权日": "2025-06-10", "派息比例": 2.5},
            }]},
            collected_at=NOW, start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
            run_id="factor-missing-close-input", data_root=str(tmp_path / "data"),
            manifest_root=str(tmp_path / "manifests"), catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"), code_version="test",
        )
        import pyarrow as pa
        import pyarrow.parquet as pq
        _publish_stock_daily_fixture(catalog, tmp_path, [
            {"security_code": "000001.SZ", "trade_date": date(2025, 6, 9), "close": 12.3},
        ], "factor-missing-close-daily")
        with pytest.raises(ValueError, match="previous trading close missing"):
            publish_corporate_action_adjustment_factors(
                None, collected_at=NOW, run_id="factor-no-close",
                data_root=str(tmp_path / "data"), manifest_root=str(tmp_path / "manifests"),
                catalog=catalog, schema_registry_path=str(root / "configs/schemas/registry.yaml"),
                quality_rules_path=str(root / "configs/quality/rules.yaml"), code_version="test",
            )
        assert catalog.list_manifests("adjustment_factors") == []


def test_conflicting_quarantined_action_does_not_change_published_adjustment_factor(tmp_path):
    from ashare_data.corporate_actions_mapping import publish_corporate_action_adjustment_factors
    import pyarrow as pa
    import pyarrow.parquet as pq

    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(load_source_registry(root / "configs/sources/registry.yaml"))
        options = {
            "collected_at": NOW, "start_date": date(2025, 1, 1), "end_date": date(2025, 12, 31),
            "data_root": str(tmp_path / "data"), "manifest_root": str(tmp_path / "manifests"),
            "catalog": catalog, "schema_registry_path": str(root / "configs/schemas/registry.yaml"),
            "quality_rules_path": str(root / "configs/quality/rules.yaml"), "code_version": "test",
        }
        canonical = publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH", "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {"实施方案公告日期": "2025-06-01", "除权日": "2025-06-10", "派息比例": 2.5},
            }]}, run_id="factor-conflict-canonical", **options,
        )
        conflict = publish_reconciled_corporate_action_batch(
            {"baostock": [{
                "security_code": "600000.SH", "dividPlanDate": "2025-06-01",
                "dividOperateDate": "2025-06-10", "dividCashPsBeforeTax": "0.30",
            }]}, run_id="factor-conflict-incoming", **options,
        )
        assert conflict["normalized_manifest"] is None
        assert conflict["quarantined_conflict_count"] == 1
        _publish_stock_daily_fixture(catalog, tmp_path, [
            {"security_code": "600000.SH", "trade_date": date(2025, 6, 9), "close": 10.2},
        ], "factor-after-conflict-daily")
        result = publish_corporate_action_adjustment_factors(
            None, collected_at=NOW, run_id="factor-after-conflict",
            data_root=str(tmp_path / "data"), manifest_root=str(tmp_path / "manifests"),
            catalog=catalog, schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"), code_version="test",
        )
        assert result["status"] == "adjustment_factors_published"
        factor_files = [item for item in catalog.list_files(result["manifest"].manifest_id)
                        if item["file_path"].endswith(".parquet")]
        rows = pq.read_table(tmp_path / "data" / factor_files[0]["file_path"]).to_pylist()
        assert len(rows) == 1
        assert rows[0]["theoretical_ex_price"] == Decimal("9.9500000000")
        assert rows[0]["previous_close"] == Decimal("10.2000000000")



def test_load_previous_closes_rejects_conflicting_source_prices(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from ashare_data.corporate_actions_mapping import load_previous_closes_from_parquet

    root = tmp_path / "normalized" / "market" / "stock_daily"
    for source, close in (("baostock", 10.2), ("akshare", 10.3)):
        folder = root / source
        folder.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([{
            "security_code": "600000.SH",
            "trade_date": date(2026, 12, 14),
            "close": close,
        }]), folder / "daily.parquet")

    with pytest.raises(ValueError, match="conflicting previous trading closes"):
        load_previous_closes_from_parquet(tmp_path, [{
            "security_code": "600000.SH",
            "ex_date": date(2026, 12, 15),
        }])



def test_corporate_action_revision_identity_follows_exact_source_record_across_ex_date_change():
    from ashare_data.corporate_actions_mapping import _find_revision_predecessors

    prior = {
        "action_id": "ca:original",
        "security_code": "600000.SH",
        "source_ids_json": '["baostock"]',
        "source_record_ids_json": '["baostock-dividend:stable-record"]',
    }
    incoming = {
        "action_id": "ca:corrected-ex-date",
        "security_code": "600000.SH",
        "source_ids_json": '["baostock"]',
        "source_record_ids_json": '["baostock-dividend:stable-record"]',
    }
    assert _find_revision_predecessors(incoming, {prior["action_id"]: prior}) == [prior]


def test_corporate_action_revision_identity_does_not_guess_without_exact_source_record_overlap():
    from ashare_data.corporate_actions_mapping import _find_revision_predecessors

    prior = {
        "action_id": "ca:original",
        "security_code": "600000.SH",
        "source_ids_json": '["baostock"]',
        "source_record_ids_json": '["baostock-dividend:old-record"]',
    }
    incoming = {
        "action_id": "ca:new",
        "security_code": "600000.SH",
        "source_ids_json": '["baostock"]',
        "source_record_ids_json": '["baostock-dividend:new-record"]',
    }
    assert _find_revision_predecessors(incoming, {prior["action_id"]: prior}) == []



def test_corporate_action_revision_identity_rejects_cross_paired_partial_source_overlap():
    from ashare_data.corporate_actions_mapping import _find_revision_predecessors

    prior = {
        "action_id": "ca:old",
        "security_code": "600000.SH",
        "source_ids_json": '["akshare","tqcenter"]',
        "source_record_ids_json": '["ak-record","tq-record"]',
    }
    incoming = {
        "action_id": "ca:new",
        "security_code": "600000.SH",
        "source_ids_json": '["akshare","baostock"]',
        "source_record_ids_json": '["tq-record","bs-record"]',
    }
    assert _find_revision_predecessors(incoming, {prior["action_id"]: prior}) == []
