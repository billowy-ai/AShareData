from pathlib import Path

import pytest

from ashare_data.metadata.source_registry import SourceRegistryError, load_source_registry, source_by_id, validate_source_registry

ROOT = Path(__file__).resolve().parents[2]


def test_loads_declared_sources_and_lookup():
    registry = load_source_registry(ROOT / "configs/sources/registry.yaml")
    ids = {item["source_id"] for item in registry["sources"]}
    assert {"tqcenter", "akshare", "cninfo", "exchange_bse"}.issubset(ids)
    assert source_by_id(registry, "tqcenter")["priority"] == 1


@pytest.mark.parametrize("data, message", [
    ([], "root must be a mapping"),
    ({"source_registry_version": "1", "sources": []}, "non-empty list"),
    ({"source_registry_version": "1", "sources": [{"source_id": "Bad ID"}]}, "source_id is invalid"),
    ({"source_registry_version": "1", "sources": [
        {"source_id": "akshare", "name": "A", "source_type": "python_library", "status": "configured", "priority": 1, "domains": ["market"]},
        {"source_id": "akshare", "name": "B", "source_type": "python_library", "status": "configured", "priority": 1, "domains": ["market"]},
    ]}, "Duplicate source_id"),
])
def test_rejects_invalid_source_registry(data, message):
    with pytest.raises(SourceRegistryError, match=message):
        validate_source_registry(data)


def test_rejects_duplicate_yaml_keys(tmp_path):
    path = tmp_path / "sources.yaml"
    path.write_text('source_registry_version: "1"\nsources: []\nsources: []\n', encoding="utf-8")
    with pytest.raises(SourceRegistryError, match="Duplicate YAML mapping key"):
        load_source_registry(path)


def test_unknown_source_lookup_fails():
    registry = {"source_registry_version": "1", "sources": [
        {"source_id": "akshare", "name": "A", "source_type": "python_library", "status": "configured", "priority": 1, "domains": ["market"]}
    ]}
    with pytest.raises(KeyError, match="Unknown source_id"):
        source_by_id(registry, "missing")
