from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ashare_data.collection import (
    BaseCollector, CollectionEngine, CollectionRequest, CollectorRegistry,
)
from ashare_data.metadata import MetadataCatalog, read_manifest

ROOT = Path(__file__).resolve().parents[2]


class FakeCollector(BaseCollector):
    source_id = "akshare"
    dataset_name = "stock_daily"

    def __init__(self, records=None, fail_first=False):
        self.records = records if records is not None else [
            {"security_code": "600000.SH", "trade_date": date(2026, 12, 17), "close": Decimal("10.25")},
            {"security_code": "600000.SH", "trade_date": date(2026, 12, 18), "close": Decimal("10.50")},
        ]
        self.fail_first = fail_first
        self.calls = 0

    def collect(self, request):
        self.calls += 1
        assert request.start_date == date(2026, 12, 17)
        if self.fail_first and self.calls == 1:
            raise ConnectionError("temporary source outage")
        yield from self.records


def _request(run_id="sample-run-001", **kwargs):
    return CollectionRequest(
        source_id="akshare",
        dataset_name="stock_daily",
        run_id=run_id,
        start_date=date(2026, 12, 17),
        end_date=date(2026, 12, 18),
        security_codes=("600000.SH",),
        **kwargs,
    )


def _engine(tmp_path, collector, *, max_retries=1):
    registry = CollectorRegistry()
    registry.register(collector)
    catalog = MetadataCatalog(tmp_path / "catalog.duckdb")
    engine = CollectionEngine(
        registry_path=ROOT / "configs/sources/registry.yaml",
        raw_root=tmp_path / "data/raw",
        manifest_root=tmp_path / "metadata/manifests",
        catalog=catalog,
        collectors=registry,
        code_version="test-commit",
        max_retries=max_retries,
    )
    return engine, catalog


def test_collection_writes_raw_jsonl_manifest_and_catalog(tmp_path):
    collector = FakeCollector()
    engine, catalog = _engine(tmp_path, collector)
    result = engine.run(_request())

    assert result.row_count == 2
    assert result.raw_file.exists()
    lines = result.raw_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert '"close":"10.25"' in lines[0]
    manifest = read_manifest(result.manifest_path)
    assert manifest.layer == "RAW"
    assert manifest.source_id == "akshare"
    assert manifest.min_date == date(2026, 12, 17)
    assert manifest.max_date == date(2026, 12, 18)
    assert manifest.files[0].sha256
    rows = catalog.list_manifests("raw_stock_daily")
    assert len(rows) == 1
    assert rows[0]["manifest_id"] == result.manifest_id
    attempts = catalog.collection_attempt_evidence()
    assert len(attempts) == 1
    assert attempts[0]["run_id"] == "sample-run-001"
    assert attempts[0]["row_count"] == 2
    assert attempts[0]["manifest_id"] == result.manifest_id
    assert attempts[0]["data_max_date"] == date(2026, 12, 18)
    assert "error_message" not in attempts[0]
    catalog.close()


def test_same_run_is_idempotent_and_does_not_refetch(tmp_path):
    collector = FakeCollector()
    engine, catalog = _engine(tmp_path, collector)
    first = engine.run(_request())
    second = engine.run(_request())

    assert first.manifest_id == second.manifest_id
    assert second.reused is True
    assert collector.calls == 1
    catalog.close()


def test_run_id_cannot_be_reused_for_different_request(tmp_path):
    collector = FakeCollector()
    engine, catalog = _engine(tmp_path, collector)
    engine.run(_request())
    changed = _request(parameters={"adjust": "none"})

    with pytest.raises(ValueError, match="different collection request"):
        engine.run(changed)
    assert collector.calls == 1
    catalog.close()


def test_collection_retries_transient_connection_failure(tmp_path, caplog):
    caplog.set_level("INFO")
    collector = FakeCollector(fail_first=True)
    engine, catalog = _engine(tmp_path, collector, max_retries=1)
    result = engine.run(_request())

    assert result.row_count == 2
    assert result.retry_count == 1
    stats = {item["source_id"]: item for item in catalog.source_run_health()}
    assert stats["akshare"]["retry_count"] == 1
    assert catalog.dataset_run_health()[0]["retry_count"] == 1
    assert collector.calls == 2
    assert "collection_retry" in caplog.text
    assert "collection_completed" in caplog.text
    catalog.close()


def test_collection_does_not_retry_invalid_record_type(tmp_path):
    collector = FakeCollector(records=["not-a-mapping"])
    engine, catalog = _engine(tmp_path, collector, max_retries=3)

    with pytest.raises(TypeError, match="mappings"):
        engine.run(_request())
    assert collector.calls == 1
    catalog.close()


def test_request_rejects_invalid_scope_and_duplicate_codes():
    with pytest.raises(ValueError, match="later"):
        CollectionRequest("akshare", "stock_daily", "run-1", date(2026, 12, 19), date(2026, 12, 18))
    with pytest.raises(ValueError, match="duplicates"):
        CollectionRequest("akshare", "stock_daily", "run-1", security_codes=("600000.SH", "600000.SH"))
    with pytest.raises(ValueError, match="CODE.SH"):
        CollectionRequest("akshare", "stock_daily", "run-1", security_codes=("600000",))


@pytest.mark.parametrize("record", [
    {"security_code": "000001.SZ", "trade_date": date(2026, 12, 17), "close": 1.0},
    {"security_code": "600000.SH", "trade_date": date(2026, 12, 19), "close": 1.0},
])
def test_collection_rejects_records_outside_requested_scope(tmp_path, record):
    collector = FakeCollector(records=[record])
    engine, catalog = _engine(tmp_path, collector)
    with pytest.raises(ValueError, match="out-of-scope|after requested range"):
        engine.run(_request())
    catalog.close()


def test_collection_refuses_orphan_raw_file(tmp_path):
    collector = FakeCollector()
    engine, catalog = _engine(tmp_path, collector)
    orphan = tmp_path / "data/raw/akshare/stock_daily/sample-run-001/records.jsonl"
    orphan.parent.mkdir(parents=True)
    orphan.write_text('{"unexpected":true}\\n', encoding="utf-8")
    with pytest.raises(ValueError, match="orphan raw file"):
        engine.run(_request())
    assert collector.calls == 0
    catalog.close()


def test_request_rejects_invalid_date_type_and_version_type():
    with pytest.raises(TypeError, match="start_date"):
        CollectionRequest("akshare", "stock_daily", "run-1", start_date="2026-12-18")
    with pytest.raises(ValueError, match="dataset_version"):
        CollectionRequest("akshare", "stock_daily", "run-1", dataset_version=None)


def test_registry_rejects_duplicate_collector():
    collector = FakeCollector()
    registry = CollectorRegistry()
    registry.register(collector)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(collector)



def test_collection_attempt_history_measures_success_and_excludes_reuse(tmp_path):
    collector = FakeCollector()
    engine, catalog = _engine(tmp_path, collector)
    first = engine.run(_request())
    second = engine.run(_request())
    assert second.reused is True
    stats = {item["source_id"]: item for item in catalog.source_run_health()}
    assert stats["akshare"]["measured_attempt_count"] == 1
    assert stats["akshare"]["success_count"] == 1
    assert stats["akshare"]["reused_count"] == 1
    assert stats["akshare"]["retry_count"] == 0
    dataset_stats = catalog.dataset_run_health()
    assert dataset_stats[0]["dataset_name"] == "raw_stock_daily"
    assert dataset_stats[0]["measured_attempt_count"] == 1
    assert dataset_stats[0]["reused_count"] == 1
    catalog.close()


def test_failed_collection_is_recorded_for_source_health(tmp_path):
    collector = FakeCollector(records=["invalid"])
    engine, catalog = _engine(tmp_path, collector, max_retries=0)
    with pytest.raises(TypeError):
        engine.run(_request())
    stats = {item["source_id"]: item for item in catalog.source_run_health()}
    assert stats["akshare"]["measured_attempt_count"] == 1
    assert stats["akshare"]["failure_count"] == 1
    catalog.close()



def test_failed_transient_collection_persists_retry_count(tmp_path):
    class AlwaysUnavailable(FakeCollector):
        def collect(self, request):
            self.calls += 1
            raise ConnectionError("source unavailable")

    collector = AlwaysUnavailable()
    engine, catalog = _engine(tmp_path, collector, max_retries=2)
    from ashare_data.collection.engine import CollectionError

    with pytest.raises(CollectionError):
        engine.run(_request())
    stats = {item["source_id"]: item for item in catalog.source_run_health()}
    assert stats["akshare"]["failure_count"] == 1
    assert stats["akshare"]["retry_count"] == 2
    dataset_stats = catalog.dataset_run_health()
    assert dataset_stats[0]["retry_count"] == 2
    catalog.close()


def test_collection_attempt_rejects_negative_retry_count(tmp_path):
    from datetime import datetime, timezone

    catalog = MetadataCatalog(tmp_path / "retry-validation.duckdb")
    now = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="retry_count"):
        catalog.record_collection_attempt(
            source_id="akshare", dataset_name="stock_daily", run_id="bad-retry",
            started_at=now, finished_at=now, status="failed", retry_count=-1,
        )
    catalog.close()
