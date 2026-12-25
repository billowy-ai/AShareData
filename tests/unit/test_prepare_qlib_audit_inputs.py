import hashlib
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq

from scripts.prepare_qlib_audit_inputs import _read_manifest_rows, lifecycle_intervals_from_events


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
