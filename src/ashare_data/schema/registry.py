"""Load, validate and materialize the declarative AShareData schema registry."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import yaml

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_ARROW_TYPES: dict[str, pa.DataType] = {
    "string": pa.string(), "bool": pa.bool_(), "date": pa.date32(),
    "int8": pa.int8(), "int16": pa.int16(), "int32": pa.int32(), "int64": pa.int64(),
    "float32": pa.float32(), "float64": pa.float64(),
    "decimal": pa.decimal128(38, 10),
    # Ambiguous source representations have a deterministic canonical Arrow type.
    "decimal_or_float64": pa.float64(),
    "decimal_or_int64": pa.int64(),
    "timestamp_us_utc": pa.timestamp("us", tz="UTC"),
}


class SchemaRegistryError(ValueError):
    """Raised when a schema registry is malformed or unsupported."""


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys instead of overwriting."""


def _construct_unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as exc:
            raise SchemaRegistryError("Registry mappings must use scalar keys") from exc
        if duplicate:
            raise SchemaRegistryError(f"Duplicate YAML mapping key: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_registry(path: str | Path) -> dict[str, Any]:
    """Load YAML and validate registry, dataset, field, enum and key contracts."""
    registry_path = Path(path)
    try:
        with registry_path.open("r", encoding="utf-8") as stream:
            data = yaml.load(stream, Loader=_UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as exc:
        if isinstance(exc, SchemaRegistryError):
            raise
        raise SchemaRegistryError(f"Cannot load schema registry {registry_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise SchemaRegistryError("Registry root must be a YAML mapping")
    if not isinstance(data.get("schema_registry_version"), str) or not data["schema_registry_version"].strip():
        raise SchemaRegistryError("Registry schema_registry_version must be a non-empty string")
    datasets = data.get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        raise SchemaRegistryError("Registry datasets must be a non-empty mapping")
    for name, dataset in datasets.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise SchemaRegistryError(f"Invalid dataset name: {name!r}")
        _validate_dataset(name, dataset)
    return data


def _validate_dataset(name: str, dataset: Any) -> None:
    if not isinstance(dataset, dict):
        raise SchemaRegistryError(f"Dataset {name!r} must be a mapping")
    if dataset.get("layer") not in {"RAW", "NORMALIZED", "DERIVED"}:
        raise SchemaRegistryError(f"Dataset {name!r} layer must be RAW, NORMALIZED or DERIVED")
    primary_key, fields = dataset.get("primary_key"), dataset.get("fields")
    if not isinstance(primary_key, list) or not primary_key or any(not isinstance(k, str) for k in primary_key):
        raise SchemaRegistryError(f"Dataset {name!r} must declare a non-empty string primary_key")
    if len(set(primary_key)) != len(primary_key):
        raise SchemaRegistryError(f"Dataset {name!r} primary_key contains duplicates")
    if not isinstance(fields, dict) or not fields:
        raise SchemaRegistryError(f"Dataset {name!r} must declare non-empty fields")

    for field_name, definition in fields.items():
        if not isinstance(field_name, str) or not _NAME.fullmatch(field_name):
            raise SchemaRegistryError(f"Invalid field name {field_name!r} in {name}")
        if not isinstance(definition, dict):
            raise SchemaRegistryError(f"{name}.{field_name} definition must be a mapping")
        logical_type = definition.get("type")
        if not isinstance(logical_type, str) or logical_type not in _ARROW_TYPES:
            raise SchemaRegistryError(f"Unsupported Arrow logical type {logical_type!r} at {name}.{field_name}")
        if not isinstance(definition.get("nullable"), bool):
            raise SchemaRegistryError(f"{name}.{field_name} must declare nullable as a boolean")
        enum_values = definition.get("enum")
        if enum_values is not None:
            if (logical_type != "string" or not isinstance(enum_values, list) or not enum_values
                    or any(not isinstance(v, str) for v in enum_values)
                    or len(set(enum_values)) != len(enum_values)):
                raise SchemaRegistryError(f"{name}.{field_name} enum must be a unique non-empty string list on a string field")

    missing = [field for field in primary_key if field not in fields]
    if missing:
        raise SchemaRegistryError(f"Dataset {name!r} primary_key fields are missing from fields: {missing}")
    nullable = [field for field in primary_key if fields[field]["nullable"]]
    if nullable:
        raise SchemaRegistryError(f"Dataset {name!r} primary_key fields must be non-nullable: {nullable}")


def arrow_schema_for(registry: dict[str, Any], dataset_name: str) -> pa.Schema:
    """Build a deterministic PyArrow schema; logical type and unit remain in metadata."""
    try:
        dataset = registry["datasets"][dataset_name]
    except (KeyError, TypeError) as exc:
        raise KeyError(f"Unknown schema dataset: {dataset_name}") from exc
    _validate_dataset(dataset_name, dataset)
    fields = []
    for field_name, definition in dataset["fields"].items():
        metadata = {b"logical_type": definition["type"].encode("utf-8")}
        if "unit" in definition:
            metadata[b"unit"] = str(definition["unit"]).encode("utf-8")
        if "enum" in definition:
            metadata[b"enum"] = "|".join(definition["enum"]).encode("utf-8")
        fields.append(pa.field(field_name, _ARROW_TYPES[definition["type"]],
                               nullable=definition["nullable"], metadata=metadata))
    return pa.schema(fields, metadata={b"dataset": dataset_name.encode("utf-8"),
                                       b"schema_registry_version": registry["schema_registry_version"].encode("utf-8")})


def validate_table(table: pa.Table, registry: dict[str, Any], dataset_name: str, *, exact: bool = True) -> None:
    """Validate column order/presence, Arrow types, non-null constraints and enums."""
    if not isinstance(table, pa.Table):
        raise TypeError("table must be a pyarrow.Table")
    expected = arrow_schema_for(registry, dataset_name)
    actual_names = table.schema.names
    expected_names = expected.names
    if exact and actual_names != expected_names:
        raise SchemaRegistryError(f"{dataset_name} columns differ: expected {expected_names}, got {actual_names}")
    missing = [name for name in expected_names if name not in actual_names]
    if missing:
        raise SchemaRegistryError(f"{dataset_name} is missing columns: {missing}")
    definitions = registry["datasets"][dataset_name]["fields"]
    for field in expected:
        actual_field = table.schema.field(field.name)
        if actual_field.type != field.type:
            raise SchemaRegistryError(f"{dataset_name}.{field.name} type mismatch: expected {field.type}, got {actual_field.type}")
        column = table[field.name]
        if not field.nullable and column.null_count:
            raise SchemaRegistryError(f"{dataset_name}.{field.name} is non-nullable but contains nulls")
        allowed = definitions[field.name].get("enum")
        if allowed is not None:
            invalid = sorted({value for value in column.to_pylist() if value is not None and value not in allowed})
            if invalid:
                raise SchemaRegistryError(f"{dataset_name}.{field.name} contains values outside enum: {invalid}")
