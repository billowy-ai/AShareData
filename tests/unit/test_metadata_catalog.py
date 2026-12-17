from datetime import datetime, timezone
from pathlib import Path

import pytest

from ashare_data.metadata.catalog import MetadataCatalog
from ashare_data.metadata.manifest import ManifestFile, build_manifest
from ashare_data.metadata.source_registry import load_source_registry

ROOT = Path(__file__).resolve().parents[2]


def _manifest(name, parent_ids=()):
    return build_manifest(
        dataset_name=name, dataset_version="1.0.0",
        layer="NORMALIZED" if not parent_ids else "DERIVED",
        source_id="tqcenter" if not parent_ids else None,
        collected_at=datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
        run_id=f"run-{name}", schema_registry_version="1.0.0", code_version="abc123",
        files=[ManifestFile(path=f"{name}/part.parquet", sha256="a" * 64, size_bytes=100, row_count=2)],
        row_count=2, parent_manifest_ids=parent_ids,
    )


def test_register_sources_manifest_files_and_lineage(tmp_path):
    registry = load_source_registry(ROOT / "configs/sources/registry.yaml")
    parent = _manifest("stock_daily")
    child = _manifest("adjusted_daily", [parent.manifest_id])
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        assert catalog.register_source_registry(registry) == len(registry["sources"])
        catalog.register_manifest(parent, manifest_path="metadata/manifests/parent.json")
        catalog.register_manifest(child, manifest_path="metadata/manifests/child.json")
        rows = catalog.list_manifests("stock_daily")
        assert rows[0]["manifest_id"] == parent.manifest_id
        assert rows[0]["file_count"] == 1
        assert catalog.list_files(parent.manifest_id)[0]["sha256"] == "a" * 64
        assert catalog.lineage(child.manifest_id) == [parent.manifest_id]


def test_manifest_rejects_unknown_source_and_parent(tmp_path):
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        with pytest.raises(ValueError, match="Unknown source_id"):
            catalog.register_manifest(_manifest("stock_daily"))
        with pytest.raises(ValueError, match="Unknown parent"):
            catalog.register_manifest(_manifest("derived", ["b" * 64]))


def test_catalog_is_persistent_and_closed_guarded(tmp_path):
    path = tmp_path / "catalog.duckdb"
    manifest = _manifest("stock_daily")
    with MetadataCatalog(path) as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        catalog.register_manifest(manifest)
    with MetadataCatalog(path) as catalog:
        assert catalog.list_manifests("stock_daily")[0]["manifest_id"] == manifest.manifest_id
    catalog.close()
    with pytest.raises(RuntimeError, match="closed"):
        catalog.list_manifests("stock_daily")
