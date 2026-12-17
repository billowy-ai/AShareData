"""Load and validate the declarative data-source registry."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_SOURCE_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_SOURCE_TYPES = {"desktop_api", "python_library", "official_disclosure", "official_exchange", "http_api", "local_file"}
_STATUSES = {"configured", "unverified", "validated", "disabled"}


class SourceRegistryError(ValueError):
    """Raised when the source registry is malformed."""


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise SourceRegistryError(f"Duplicate YAML mapping key: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def validate_source_registry(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SourceRegistryError("Source registry root must be a mapping")
    version = data.get("source_registry_version")
    if not isinstance(version, str) or not version.strip():
        raise SourceRegistryError("source_registry_version must be a non-empty string")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        raise SourceRegistryError("sources must be a non-empty list")
    seen: set[str] = set()
    for index, source in enumerate(sources):
        prefix = f"sources[{index}]"
        if not isinstance(source, dict):
            raise SourceRegistryError(f"{prefix} must be a mapping")
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise SourceRegistryError(f"{prefix}.source_id is invalid")
        if source_id in seen:
            raise SourceRegistryError(f"Duplicate source_id: {source_id}")
        seen.add(source_id)
        if not isinstance(source.get("name"), str) or not source["name"].strip():
            raise SourceRegistryError(f"{prefix}.name must be non-empty")
        if source.get("source_type") not in _SOURCE_TYPES:
            raise SourceRegistryError(f"{prefix}.source_type is unsupported")
        if source.get("status") not in _STATUSES:
            raise SourceRegistryError(f"{prefix}.status is unsupported")
        priority = source.get("priority")
        if not isinstance(priority, int) or isinstance(priority, bool) or priority < 1:
            raise SourceRegistryError(f"{prefix}.priority must be a positive integer")
        domains = source.get("domains")
        if not isinstance(domains, list) or not domains or any(not isinstance(v, str) or not v.strip() for v in domains):
            raise SourceRegistryError(f"{prefix}.domains must be a non-empty string list")
        if len(set(domains)) != len(domains):
            raise SourceRegistryError(f"{prefix}.domains contains duplicates")
        if not isinstance(source.get("notes", ""), str):
            raise SourceRegistryError(f"{prefix}.notes must be a string")
    return data


def load_source_registry(path: str | Path) -> dict[str, Any]:
    registry_path = Path(path)
    try:
        with registry_path.open("r", encoding="utf-8") as stream:
            data = yaml.load(stream, Loader=_UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as exc:
        if isinstance(exc, SourceRegistryError):
            raise
        raise SourceRegistryError(f"Cannot load source registry {registry_path}: {exc}") from exc
    return validate_source_registry(data)


def source_by_id(registry: dict[str, Any], source_id: str) -> dict[str, Any]:
    validate_source_registry(registry)
    for source in registry["sources"]:
        if source["source_id"] == source_id:
            return dict(source)
    raise KeyError(f"Unknown source_id: {source_id}")
