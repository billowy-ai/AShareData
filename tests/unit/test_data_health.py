from datetime import datetime, timezone

import pytest

from ashare_data.health import analyze_data_health, write_health_report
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
