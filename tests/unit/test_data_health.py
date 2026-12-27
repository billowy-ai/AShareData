from datetime import datetime, timezone

import pytest

from ashare_data.health import (
    analyze_data_health, audit_pit_records, compare_membership_snapshots,
    record_membership_snapshot_comparison, write_health_report,
)
from ashare_data.metadata.catalog import MetadataCatalog
from ashare_data.metadata.manifest import ManifestFile, build_manifest


class EmptyCatalog:
    def health_inventory(self, **kwargs):
        return {"sources": [], "datasets": []}


def _manifest(name="stock_daily", *, layer="NORMALIZED", source_id="tqcenter",
              quality_status="passed", max_date=None, parents=()):
    return build_manifest(
        dataset_name=name, dataset_version="1.0", layer=layer, source_id=source_id,
        collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc), run_id=f"run-{name}",
        schema_registry_version="1.8.0", code_version="abc",
        files=[ManifestFile(path=f"{name}/part.parquet", sha256="a" * 64, size_bytes=10, row_count=2)],
        row_count=2, max_date=max_date, parent_manifest_ids=parents, quality_status=quality_status,
    )


def test_empty_catalog_is_not_assessed():
    report = analyze_data_health(EmptyCatalog())
    assert report["status"] == "not_assessed"
    assert report["aggregate_score"] is None
    assert report["coverage"]["assessed_ratio"] == 0


def test_missing_evidence_stays_unknown_and_not_in_score():
    class Catalog:
        def health_inventory(self, **kwargs):
            return {"sources": [{"source_id": "tqcenter", "status": "configured"}],
                    "datasets": [{"dataset_name": "events", "layer": "NORMALIZED",
                                  "latest_manifest_id": "x", "latest_version": "1",
                                  "source_id": None, "row_count": 0, "file_count": 0,
                                  "quality_status": "not_checked", "max_date": None,
                                  "parent_count": 0}]}
    report = analyze_data_health(Catalog())
    dataset = report["datasets"][0]
    assert dataset["dimensions"]["accuracy"]["status"] == "unknown"
    assert dataset["dimensions"]["reliability"]["status"] == "unknown"
    assert dataset["dimensions"]["timeliness"]["status"] == "unknown"
    assert dataset["status"] == "fail"


def test_catalog_metadata_report_and_lineage(tmp_path):
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "validated", "priority": 1, "domains": [], "notes": ""}
        ]})
        manifest = _manifest(layer="RAW", max_date=None)
        catalog.register_manifest(manifest)
        report = analyze_data_health(catalog)
    assert report["coverage"]["assessed_dataset_count"] == 1
    assert report["datasets"][0]["dimensions"]["lineage"]["status"] == "pass"
    assert report["sources"][0]["runtime_reliability"] == "unknown"
    path = write_health_report(report, tmp_path / "health.json")
    assert path.exists()
    with pytest.raises(FileExistsError):
        write_health_report({**report, "status": "changed"}, path)


def test_weights_and_freshness_validation():
    with pytest.raises(ValueError, match="timezone-aware"):
        analyze_data_health(EmptyCatalog(), as_of=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="non-negative"):
        analyze_data_health(EmptyCatalog(), weights={"accuracy": -1})
    with pytest.raises(ValueError, match="at least one"):
        analyze_data_health(EmptyCatalog(), weights={key: 0 for key in
            ("completeness", "accuracy", "timeliness", "consistency", "reliability", "lineage")})



def test_measured_source_reliability_requires_minimum_sample_count(tmp_path):
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    with MetadataCatalog(tmp_path / "reliability.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        manifest = _manifest(layer="RAW")
        catalog.register_manifest(manifest)
        for index in range(5):
            catalog.record_collection_attempt(
                source_id="tqcenter", dataset_name="stock_daily", run_id=f"run-{index}",
                started_at=now - timedelta(minutes=2), finished_at=now - timedelta(minutes=1),
                status="success", row_count=10, manifest_id=manifest.manifest_id,
            )
        report = analyze_data_health(catalog, as_of=now)
    dataset = report["datasets"][0]
    assert dataset["dimensions"]["reliability"]["status"] == "pass"
    assert dataset["dimensions"]["reliability"]["score"] == 100.0
    assert report["sources"][0]["measured_attempt_count"] == 5
    assert report["sources"][0]["runtime_reliability"] == 1.0


def test_global_score_is_not_a_simple_average_across_unlike_datasets():
    report = analyze_data_health(EmptyCatalog())
    assert report["aggregate_score"] is None
    assert report["aggregate_score_status"] == "not_calculated"


def test_small_failure_sample_is_warning_not_false_source_failure(tmp_path):
    now = datetime.now(timezone.utc)
    with MetadataCatalog(tmp_path / "small-sample.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        manifest = _manifest(layer="RAW")
        catalog.register_manifest(manifest)
        catalog.record_collection_attempt(
            source_id="tqcenter", dataset_name="stock_daily", run_id="failed-once",
            started_at=now - __import__("datetime").timedelta(minutes=2),
            finished_at=now - __import__("datetime").timedelta(minutes=1),
            status="failed", error_type="TimeoutError", error_message="sample failure",
        )
        report = analyze_data_health(catalog, as_of=now)
    assert report["datasets"][0]["dimensions"]["reliability"]["status"] == "warning"
    assert report["sources"][0]["runtime_reliability"] == 0.0


def test_explicit_coverage_benchmark_and_latest_observation_feed_completeness(tmp_path):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    with MetadataCatalog(tmp_path / "coverage.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        manifest = _manifest(layer="RAW")
        catalog.register_manifest(manifest)
        target = catalog.register_health_coverage_target(
            dataset_name="stock_daily", scope_key="CN.A_SHARE.2025",
            expected_count=1000, start_date=__import__("datetime").date(2025,1,1),
            end_date=__import__("datetime").date(2025,12,31),
        )
        catalog.record_health_coverage(target_id=target, observed_count=970,
                                        measured_at=now, evidence={"trading_days": 242})
        report = analyze_data_health(catalog, as_of=now)
    evidence = report["datasets"][0]["dimensions"]["completeness"]["evidence"][0]
    assert evidence["coverage_targets"][0]["coverage_ratio"] == 0.97
    assert report["datasets"][0]["dimensions"]["completeness"]["status"] == "warning"


def test_independent_cross_source_comparison_and_membership_reconciliation(tmp_path):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    with MetadataCatalog(tmp_path / "compare.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        catalog.register_manifest(_manifest(layer="RAW"))
        catalog.record_health_comparison(
            dataset_name="stock_daily", comparison_type="price_bar",
            left_source="akshare", right_source="baostock", sample_count=100,
            mismatch_count=8, measured_at=now, evidence={"field": "close"},
        )
        catalog.record_health_comparison(
            dataset_name="stock_daily", comparison_type="industry_membership",
            left_source="akshare", right_source="tqcenter", sample_count=100,
            mismatch_count=2, measured_at=now, evidence={"taxonomy": "sw"},
        )
        report = analyze_data_health(catalog, as_of=now)
    dataset = report["datasets"][0]
    assert dataset["dimensions"]["accuracy"]["status"] == "fail"
    assert len(dataset["membership_reconciliation"]) == 1
    assert dataset["membership_reconciliation"][0]["mismatch_count"] == 2


def test_pit_audit_flags_future_information_snapshot_only_and_bad_intervals():
    from datetime import date, timedelta

    cutoff = datetime(2026, 12, 19, tzinfo=timezone.utc)
    rows = [
        {"record_id": "visible", "available_at": cutoff - timedelta(days=1),
         "temporal_precision": "effective_interval", "valid_from": date(2026,1,1),
         "valid_to": None},
        {"record_id": "future", "available_at": cutoff + timedelta(days=1)},
        {"record_id": "snapshot", "available_at": cutoff,
         "temporal_precision": "snapshot_only"},
        {"record_id": "bad-interval", "available_at": cutoff,
         "temporal_precision": "effective_interval", "valid_from": date(2026,1,2),
         "valid_to": date(2026,1,1)},
        {"record_id": "missing"},
    ]
    result = audit_pit_records(rows, as_of_date=date(2026,12,1), knowledge_cutoff=cutoff)
    assert result["eligible_count"] == 1
    assert result["finding_counts"]["future_information"] == 1
    assert result["finding_counts"]["snapshot_only_in_effective_query"] == 1
    assert result["finding_counts"]["invalid_effective_interval"] == 1
    assert result["finding_counts"]["missing_availability_timestamp"] == 1


def test_pit_audit_rejects_naive_knowledge_cutoff():
    from datetime import date

    with pytest.raises(ValueError, match="timezone-aware"):
        audit_pit_records([], as_of_date=date(2026,1,1),
                          knowledge_cutoff=datetime(2026,1,1))


def test_pit_findings_are_persisted_and_block_dataset_health(tmp_path):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    with MetadataCatalog(tmp_path / "pit.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        catalog.register_manifest(_manifest(layer="RAW"))
        catalog.record_health_pit_finding(
            dataset_name="stock_daily", finding_type="future_information",
            severity="error", finding_count=2, checked_at=now,
            evidence={"sample_ids": ["a", "b"]},
        )
        report = analyze_data_health(catalog, as_of=now)
    assert report["datasets"][0]["pit_risk"]["status"] == "fail"
    assert report["datasets"][0]["status"] == "fail"
    assert report["pit_risk_summary"]["dataset_count_with_findings"] == 1
    assert any(item["dimension"] == "pit_risk" for item in report["critical_findings"])


def test_single_source_quality_pass_does_not_claim_independent_accuracy(tmp_path):
    with MetadataCatalog(tmp_path / "single-source.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        catalog.register_manifest(_manifest(layer="RAW", quality_status="passed"))
        report = analyze_data_health(catalog)
    accuracy = report["datasets"][0]["dimensions"]["accuracy"]
    assert accuracy["status"] == "unknown"
    assert accuracy["score"] is None


def test_industry_and_concept_membership_snapshot_reconciliation():
    left = [
        {"taxonomy": "SW", "taxonomy_version": "2021", "industry_code": "801010",
         "snapshot_date": __import__("datetime").date(2026,12,18), "member_code": "000001.SZ"},
        {"taxonomy": "SW", "taxonomy_version": "2021", "industry_code": "801010",
         "snapshot_date": __import__("datetime").date(2026,12,18), "member_code": "000002.SZ"},
    ]
    right = [dict(left[0]), {
        "taxonomy": "SW", "taxonomy_version": "2021", "industry_code": "801010",
        "snapshot_date": __import__("datetime").date(2026,12,18), "member_code": "000003.SZ",
    }]
    result = compare_membership_snapshots(
        left, right, left_source="akshare", right_source="tqcenter",
        category_field="industry_code",
    )
    assert result["compared_scope_count"] == 1
    assert result["symmetric_difference_count"] == 2
    assert result["mismatch_rate"] == 0.666667


def test_membership_comparison_persists_as_health_accuracy_evidence(tmp_path):
    from datetime import date

    now = datetime(2026,12,19,tzinfo=timezone.utc)
    left = [{"taxonomy":"EASTMONEY","taxonomy_version":"current","concept_code":"C1",
             "snapshot_date":date(2026,12,18),"member_code":f"{index:06d}.SZ"}
            for index in range(1,11)]
    right = [dict(row) for row in left]
    with MetadataCatalog(tmp_path / "membership.duckdb") as catalog:
        catalog.register_source_registry({"sources":[
            {"source_id":"tqcenter","name":"TQ","source_type":"desktop","status":"configured",
             "priority":1,"domains":[],"notes":""}
        ]})
        catalog.register_manifest(_manifest(layer="RAW"))
        record_membership_snapshot_comparison(
            catalog,dataset_name="stock_daily",left_rows=left,right_rows=right,
            left_source="akshare",right_source="tqcenter",category_field="concept_code",
            measured_at=now,
        )
        report=analyze_data_health(catalog,as_of=now)
    assert report["datasets"][0]["membership_reconciliation"][0]["comparison_type"] == "concept_membership"
    assert report["datasets"][0]["dimensions"]["accuracy"]["status"] == "pass"


def test_pit_audit_detects_overlapping_effective_intervals():
    from datetime import date

    cutoff = datetime(2026,12,19,tzinfo=timezone.utc)
    records = [
        {"record_id":"a","taxonomy":"SW","taxonomy_version":"2021","industry_code":"801010",
         "member_code":"000001.SZ","available_at":cutoff,"temporal_precision":"effective_interval",
         "valid_from":date(2026,1,1),"valid_to":date(2026,7,1)},
        {"record_id":"b","taxonomy":"SW","taxonomy_version":"2021","industry_code":"801010",
         "member_code":"000001.SZ","available_at":cutoff,"temporal_precision":"effective_interval",
         "valid_from":date(2026,6,1),"valid_to":None},
    ]
    result=audit_pit_records(records,as_of_date=date(2026,6,15),knowledge_cutoff=cutoff)
    assert result["finding_counts"]["overlapping_effective_intervals"] == 1


def test_membership_reconciliation_counts_unmatched_scopes():
    from datetime import date

    left=[{"taxonomy":"SW","taxonomy_version":"2021","industry_code":"A",
           "snapshot_date":date(2026,12,18),"member_code":"000001.SZ"}]
    right=[{"taxonomy":"SW","taxonomy_version":"2021","industry_code":"B",
            "snapshot_date":date(2026,12,18),"member_code":"000002.SZ"}]
    result=compare_membership_snapshots(
        left,right,left_source="akshare",right_source="tqcenter",category_field="industry_code")
    assert result["compared_scope_count"] == 0
    assert result["unmatched_scope_count"] == 2
    assert result["mismatch_rate"] == 1.0
    assert result["status"] == "measured"



def test_health_report_includes_ledger_without_upgrading_rt_status():
    from ashare_data.real_data_validation import parse_real_data_validation_ledger

    ledger = parse_real_data_validation_ledger(
        "| RT-001 | Security master | CN | L1-L2 | 部分通过：bounded sample |"
    )
    report = analyze_data_health(EmptyCatalog(), validation_ledger=ledger)
    validation = report["real_data_validation"]
    assert validation["status"] == "ledger_imported_not_independently_verified"
    assert validation["item_count"] == 1
    assert validation["status_counts"]["partial"] == 1
    assert validation["passed_count"] == 0



def test_health_report_contains_json_safe_collection_attempt_evidence(tmp_path):
    import json

    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    with MetadataCatalog(tmp_path / "run-evidence.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        manifest = _manifest(layer="RAW")
        catalog.register_manifest(manifest)
        catalog.record_collection_attempt(
            source_id="tqcenter", dataset_name="raw_stock_daily", run_id="run-123",
            started_at=now, finished_at=now, status="success", retry_count=1,
            row_count=2, manifest_id=manifest.manifest_id,
        )
        report = analyze_data_health(catalog, as_of=now)
    json.dumps(report)
    assert report["collection_runs"][0]["retry_count"] == 1
    attempt = report["collection_attempts"][0]
    assert attempt["run_id"] == "run-123"
    assert attempt["manifest_id"] == manifest.manifest_id
    assert attempt["started_at"].endswith("+00:00")
    assert attempt["data_max_date"] is None
    assert "error_message" not in attempt



def test_health_coverage_evidence_exposes_denominator_provenance(tmp_path):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    with MetadataCatalog(tmp_path / "coverage-provenance.duckdb") as catalog:
        catalog.register_source_registry({"sources": [
            {"source_id": "tqcenter", "name": "TQ", "source_type": "desktop",
             "status": "configured", "priority": 1, "domains": [], "notes": ""}
        ]})
        catalog.register_manifest(_manifest(name="trade_calendar", layer="RAW"))
        target_id = catalog.register_health_coverage_target(
            dataset_name="trade_calendar", scope_key="market=CN|calendar_year=2026",
            expected_count=240, denominator_evidence={
                "reference": "official-calendar", "method": "count official sessions",
                "measured_at": now.isoformat(),
            },
        )
        catalog.record_health_coverage(
            target_id=target_id, observed_count=239, measured_at=now,
            evidence={"reference": "normalized-calendar", "method": "count unique sessions"},
        )
        report = analyze_data_health(catalog, as_of=now)
    target = report["datasets"][0]["dimensions"]["completeness"]["evidence"][0]["coverage_targets"][0]
    assert target["denominator_evidence"]["reference"] == "official-calendar"
    assert target["coverage_ratio"] == round(239 / 240, 4)



def test_d2_health_report_is_reproducible_and_never_promotes_rt_status():
    from ashare_data.real_data_validation import parse_real_data_validation_ledger

    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    ledger = parse_real_data_validation_ledger(
        "| RT-018 | AKShare bars | 600000.SH | L1-L2 | 部分通过：L1 only |"
    )
    first = analyze_data_health(EmptyCatalog(), as_of=now, validation_ledger=ledger)
    second = analyze_data_health(EmptyCatalog(), as_of=now, validation_ledger=ledger)
    assert first == second
    assert first["report_schema_version"] == "1.3.0"
    assert first["real_data_validation"]["evidence_integrity_summary"]["evidence_count"] == 0
    assert first["real_data_validation"]["status_counts"]["partial"] == 1
    assert first["real_data_validation"]["passed_count"] == 0
    assert first["status"] == "not_assessed"



def test_file_registration_alone_does_not_claim_data_completeness():
    class Catalog:
        def health_inventory(self, **kwargs):
            return {
                "sources": [],
                "datasets": [{
                    "dataset_name": "stock_daily", "layer": "NORMALIZED",
                    "latest_manifest_id": "manifest-1", "latest_version": "1",
                    "source_id": None, "row_count": 100, "file_count": 1,
                    "registered_file_count": 1, "quality_status": "passed",
                    "max_date": None, "parent_count": 1,
                }],
            }

    report = analyze_data_health(Catalog())
    completeness = report["datasets"][0]["dimensions"]["completeness"]
    assert completeness["status"] == "unknown"
    assert completeness["score"] is None
    assert completeness["evidence"][0]["file_registration_complete"] is True
