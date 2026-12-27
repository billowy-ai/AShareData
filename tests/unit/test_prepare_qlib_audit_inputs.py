import hashlib
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ashare_data.metadata import MetadataCatalog, build_manifest, file_record
from ashare_data.schema.registry import load_registry
from scripts.prepare_qlib_audit_inputs import (
    _read_manifest_rows, lifecycle_intervals_from_events, prepare_inputs,
)


def test_lifecycle_interval_projection_preserves_source_facts_without_inference():
    events = [
        {
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": "600000.SH", "event_id": "listing-1",
        },
        {
            "security_code": "600000.SH", "event_type": "last_trade",
            "event_date": date(2025, 1, 2), "source": "exchange",
            "source_record_id": "last-trade-1", "event_id": "last-1",
        },
        {
            "security_code": "600000.SH", "event_type": "delist",
            "event_date": date(2025, 2, 3), "source": "exchange",
            "source_record_id": "delist-1", "event_id": "delist-1",
        },
    ]
    rows = lifecycle_intervals_from_events(events)
    assert [row["lifecycle_type"] for row in rows] == ["delisting", "listing"]
    listing = next(row for row in rows if row["lifecycle_type"] == "listing")
    assert listing["valid_from"] == "1999-11-10"
    assert listing["valid_to"] == "2025-02-03"
    assert listing["source_record_id"] == "600000.SH"
    assert listing["event_id"] == "listing-1"
    assert "delist-1" in listing["valid_to_evidence_json"]
    assert next(row for row in rows if row["lifecycle_type"] == "delisting")["valid_from"] == "2025-02-03"


def test_lifecycle_interval_projection_rejects_invalid_security_codes():
    try:
        lifecycle_intervals_from_events([{
            "security_code": "600000", "event_type": "listing",
            "event_date": date(1999, 11, 10),
        }])
    except ValueError as exc:
        assert "security_code" in str(exc)
    else:
        raise AssertionError("invalid security code must be rejected")



def test_lifecycle_projection_does_not_choose_between_conflicting_terminal_dates():
    events = [
        {
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": "tq-1", "event_id": "listing-1",
        },
        {
            "security_code": "600000.SH", "event_type": "delisting",
            "event_date": date(2025, 2, 3), "source": "exchange-a",
            "source_record_id": "a-1", "event_id": "delist-a",
        },
        {
            "security_code": "600000.SH", "event_type": "termination",
            "event_date": date(2025, 2, 4), "source": "exchange-b",
            "source_record_id": "b-1", "event_id": "delist-b",
        },
    ]
    rows = lifecycle_intervals_from_events(events)
    listing = next(row for row in rows if row["lifecycle_type"] == "listing")
    assert listing["valid_to"] is None
    assert len([row for row in rows if row["lifecycle_type"] in {"delisting", "termination"}]) == 2


def test_lifecycle_projection_requires_source_record_lineage():
    try:
        lifecycle_intervals_from_events([{
            "security_code": "600000.SH", "event_type": "listing",
            "event_date": date(1999, 11, 10), "source": "tqcenter",
            "source_record_id": None,
        }])
    except ValueError as exc:
        assert "source_record_id" in str(exc)
    else:
        raise AssertionError("missing source record lineage must be rejected")



class FakeCatalog:
    def __init__(self, manifest, files):
        self.manifest = manifest
        self.files = files

    def list_manifests(self, dataset):
        return [self.manifest] if dataset == self.manifest["dataset_name"] else []

    def list_files(self, manifest_id):
        return self.files if manifest_id == self.manifest["manifest_id"] else []


def test_manifest_input_reader_checks_parquet_checksum_and_row_count(tmp_path):
    data_root = tmp_path / "data"
    data_root.mkdir()
    path = data_root / "lifecycle.parquet"
    table = pa.Table.from_pylist([{"event_id": "e1"}, {"event_id": "e2"}])
    pq.write_table(table, path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    catalog = FakeCatalog(
        {
            "manifest_id": "m-1", "dataset_name": "security_lifecycle_events",
            "quality_status": "passed", "row_count": 2,
        },
        [{"file_path": "lifecycle.parquet", "sha256": digest}],
    )
    rows = _read_manifest_rows(catalog, data_root, "security_lifecycle_events", "m-1")
    assert [row["event_id"] for row in rows] == ["e1", "e2"]

    path.write_bytes(path.read_bytes() + b"tampered")
    try:
        _read_manifest_rows(catalog, data_root, "security_lifecycle_events", "m-1")
    except ValueError as exc:
        assert "checksum mismatch" in str(exc)
    else:
        raise AssertionError("tampered parquet must be rejected")


def test_manifest_input_reader_rejects_path_traversal(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside.parquet"
    pq.write_table(pa.Table.from_pylist([{"event_id": "e1"}]), outside)
    digest = hashlib.sha256(outside.read_bytes()).hexdigest()
    catalog = FakeCatalog(
        {
            "manifest_id": "m-1", "dataset_name": "security_lifecycle_events",
            "quality_status": "passed", "row_count": 1,
        },
        [{"file_path": "../outside.parquet", "sha256": digest}],
    )
    try:
        _read_manifest_rows(catalog, root, "security_lifecycle_events", "m-1")
    except ValueError as exc:
        assert "escapes data root" in str(exc)
    else:
        raise AssertionError("manifest path traversal must be rejected")



def test_prepare_inputs_publishes_catalogued_lifecycle_interval_dataset(tmp_path):
    root = Path(__file__).resolve().parents[2]
    data_root = tmp_path / "data"
    source_dir = data_root / "normalized" / "security_lifecycle_events"
    source_dir.mkdir(parents=True)
    source_path = source_dir / "part.parquet"
    events = [
        {
            "event_id": "listing-1", "security_code": "600000.SH",
            "event_type": "listing", "event_date": date(1999, 11, 10),
            "source": "tqcenter", "source_record_id": "600000.SH",
        },
        {
            "event_id": "delist-1", "security_code": "600000.SH",
            "event_type": "delisting", "event_date": date(2025, 2, 3),
            "source": "exchange", "source_record_id": "delist-1",
        },
    ]
    pq.write_table(pa.Table.from_pylist(events), source_path)
    registry = load_registry(root / "configs/schemas/registry.yaml")
    source_file = file_record(source_path, root=data_root, row_count=len(events))
    parent = build_manifest(
        dataset_name="security_lifecycle_events", dataset_version="1.0.0",
        layer="NORMALIZED", source_id="tqcenter",
        collected_at=datetime.now(timezone.utc), run_id="lifecycle-source-test",
        schema_registry_version=registry["schema_registry_version"],
        code_version="test", files=[source_file], row_count=len(events),
        quality_status="passed",
    )
    catalog_path = tmp_path / "metadata" / "catalog.duckdb"
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source({
            "source_id": "tqcenter", "name": "TQCenter",
            "source_type": "local", "status": "active", "priority": 1,
            "domains": ["security_lifecycle"], "notes": "test fixture",
        })
        catalog.register_manifest(parent)
        output_dir = data_root / "derived" / "qlib" / "audit-inputs" / "v1"
        result = prepare_inputs(
            catalog=catalog, data_root=data_root,
            csv_manifest={
                "format": "qlib_csv", "start_date": "2020-01-01",
                "end_date": "2026-12-31",
                "files": [{
                    "symbol": "SH600000", "first_date": "2020-01-02",
                    "last_date": "2026-12-30",
                }],
            },
            lifecycle_manifest_id=parent.manifest_id,
            adjustment_manifest_id=None, output_dir=output_dir,
            schema_registry_path=root / "configs/schemas/registry.yaml",
            manifest_root=tmp_path / "metadata" / "manifests",
            code_version="test",
        )
        interval_id = result["lifecycle_interval_manifest_id"]
        interval_manifest = catalog.list_manifests("security_lifecycle_intervals")[0]
        assert interval_manifest["manifest_id"] == interval_id
        assert interval_manifest["quality_status"] == "passed"
        assert catalog.lineage(interval_id) == [parent.manifest_id]
        interval_rows = pq.read_table(result["lifecycle_interval_parquet"]).to_pylist()
        listing = next(row for row in interval_rows if row["lifecycle_type"] == "listing")
        assert listing["valid_to"] == date(2025, 2, 3)
        assert "delist-1" in listing["valid_to_evidence_json"]
        evidence = __import__("json").loads(
            Path(result["lifecycle_evidence_template"]).read_text(encoding="utf-8")
        )
        assert evidence["source_manifest_ids"] == [interval_id]



def test_lifecycle_projection_rejects_terminal_date_before_listing():
    events = [
        {
            "event_id": "listing-1", "security_code": "600000.SH",
            "event_type": "listing", "event_date": date(2000, 1, 2),
            "source": "tqcenter", "source_record_id": "listing-1",
        },
        {
            "event_id": "delist-1", "security_code": "600000.SH",
            "event_type": "delisting", "event_date": date(1999, 12, 31),
            "source": "exchange", "source_record_id": "delist-1",
        },
    ]
    try:
        lifecycle_intervals_from_events(events)
    except ValueError as exc:
        assert "does not follow listing date" in str(exc)
    else:
        raise AssertionError("terminal date before listing must be rejected")
