from datetime import date, datetime, timezone

import pytest

from ashare_data.metadata.manifest import ManifestFile, build_manifest, file_record, read_manifest, write_manifest


def _manifest(file_item):
    return build_manifest(
        dataset_name="stock_daily", dataset_version="2026.12.18.1", layer="NORMALIZED",
        source_id="tqcenter", collected_at=datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
        run_id="test-run-1", schema_registry_version="1.0.0", code_version="abc123",
        files=[file_item], row_count=2, min_date=date(2026, 12, 17), max_date=date(2026, 12, 18),
    )


def test_file_record_hashes_file_and_requires_root(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    file = root / "part.parquet"
    file.write_bytes(b"parquet fixture")
    record = file_record(file, root=root, row_count=2)
    assert record.path == "part.parquet"
    assert record.size_bytes == len(b"parquet fixture")
    assert len(record.sha256) == 64
    other_root = tmp_path / "other"
    other_root.mkdir()
    with pytest.raises(ValueError, match="inside"):
        file_record(file, root=other_root)


def test_manifest_is_content_addressed_and_round_trips(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    file = data / "part.parquet"
    file.write_bytes(b"fixture")
    manifest = _manifest(file_record(file, root=data, row_count=2))
    target = write_manifest(manifest, tmp_path / "manifests")
    restored = read_manifest(target)
    assert restored == manifest
    assert restored.manifest_id == manifest.manifest_id
    assert restored.min_date == date(2026, 12, 17)


def test_manifest_tampering_is_detected(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    file = data / "part.parquet"
    file.write_bytes(b"fixture")
    target = write_manifest(_manifest(file_record(file, root=data)), tmp_path / "manifests")
    target.write_text(target.read_text(encoding="utf-8").replace('"row_count": 2', '"row_count": 3'), encoding="utf-8")
    with pytest.raises(ValueError, match="content hash"):
        read_manifest(target)


@pytest.mark.parametrize("path", ["../escape.parquet", "/absolute.parquet", "",
                                  "C:/absolute.parquet", "C:relative.parquet",
                                  "\\\\server\\share\\file.parquet", "dir\\..\\escape.parquet"])
def test_manifest_file_rejects_unsafe_paths(path):
    with pytest.raises(ValueError):
        ManifestFile(path=path, sha256="a" * 64, size_bytes=1)


@pytest.mark.parametrize("dataset_name", ["../escape", "/absolute", "Bad-Name", ""])
def test_manifest_rejects_unsafe_dataset_names(dataset_name):
    file = ManifestFile(path="a.parquet", sha256="a" * 64, size_bytes=1)
    with pytest.raises(ValueError, match="safe snake_case"):
        build_manifest(dataset_name=dataset_name, dataset_version="1", layer="NORMALIZED",
            source_id=None, collected_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            run_id="run", schema_registry_version="1", code_version="abc",
            files=[file], row_count=0)


def test_manifest_requires_aware_timestamp_and_valid_range():
    file = ManifestFile(path="a.parquet", sha256="a" * 64, size_bytes=1)
    with pytest.raises(ValueError, match="timezone-aware"):
        build_manifest(dataset_name="stock_daily", dataset_version="1", layer="NORMALIZED",
            source_id=None, collected_at=datetime(2026, 1, 1), run_id="run",
            schema_registry_version="1", code_version="abc", files=[file], row_count=0)
    with pytest.raises(ValueError, match="later"):
        build_manifest(dataset_name="stock_daily", dataset_version="1", layer="NORMALIZED",
            source_id=None, collected_at=datetime(2026, 1, 1, tzinfo=timezone.utc), run_id="run",
            schema_registry_version="1", code_version="abc", files=[file], row_count=0,
            min_date="2026-02-01", max_date="2026-01-01")
