"""Load and validate the declarative AShareData schema registry."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import yaml

_ARROW_TYPES: dict[str, pa.DataType] = {
    "string": pa.string(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "int8": pa.int8(),
    "int16": pa.int16(),
    "int32": pa.int32(),
    "int64": pa.int64(),
    "float32": pa.float32(),
    "float64": pa.float64(),
    "decimal": pa.decimal128(38, 10),
    # The registry intentionally permits either representation. The canonical
    # Arrow mapping is float64 until a dataset declares a fixed decimal scale.
    "decimal_or_float64": pa.float64(),
    "decimal_or_int64": pa.int64(),
    "timestamp_us_utc": pa.timestamp("us", tz="UTC"),
}


class SchemaRegistryError(ValueError):
    """Raised when a schema registry is malformed or unsupported."""


def load_registry(path: str | Path) -> dict[str, Any]:
    """Load a YAML registry and validate its structural contract."""
    registry_path = Path(path)
    try:
        with registry_path.open("r", encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except (OSError, yaml.YAMLError) as exc:
        raise SchemaRegistryError(f"Cannot load schema registry {registry_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise SchemaRegistryError("Registry root must be a YAML mapping")
    for key in ("schema_registry_version", "datasets"):
        if key not in data:
            raise SchemaRegistryError(f"Registry is missing required key: {key}")
    if not isinstance(data["datasets"], dict) or not data["datasets"]:
        raise SchemaRegistryError("Registry datasets must be a non-empty mapping")

    for dataset_name, dataset in data["datasets"].items():
        _validate_dataset(dataset_name, dataset)
    return data


def _validate_dataset(name: str, dataset: Any) -> None:
    if not isinstance(dataset, dict):
        raise SchemaRegistryError(f"Dataset {name!r} must be a mapping")
    primary_key = dataset.get("primary_key")
    fields = dataset.get("fields")
    if not isinstance(primary_key, list) or not primary_key:
        raise SchemaRegistryError(f"Dataset {name!r} must declare a non-empty primary_key")
    if not isinstance(fields, dict) or not fields:
        raise SchemaRegistryError(f"Dataset {name!r} must declare non-empty fields")

    for field_name, definition in fields.items():
        if not isinstance(definition, dict):
            raise SchemaRegistryError(f"{name}.{field_name} definition must be a mapping")
        logical_type = definition.get("type")
        if logical_type not in _ARROW_TYPES:
            raise SchemaRegistryError(
                f"Unsupported Arrow logical type {logical_type!r} at {name}.{field_name}"
            )
        if not isinstance(definition.get("nullable"), bool):
            raise SchemaRegistryError(
                f"{name}.{field_name} must declare nullable as a boolean"
            )
        enum_values = definition.get("enum")
        if enum_values is not None and (
            not isinstance(enum_values, list) or not enum_values
        ):
            raise SchemaRegistryError(f"{name}.{field_name} enum must be a non-empty list")

    missing_keys = [field for field in primary_key if field not in fields]
    if missing_keys:
        raise SchemaRegistryError(
            f"Dataset {name!r} primary_key fields are missing from fields: {missing_keys}"
        )
    nullable_keys = [field for field in primary_key if fields[field]["nullable"]]
    if nullable_keys:
        raise SchemaRegistryError(
            f"Dataset {name!r} primary_key fields must be non-nullable: {nullable_keys}"
        )


def arrow_schema_for(
    registry: dict[str, Any],
    dataset_name: str,
) -> pa.Schema:
    """Build a deterministic PyArrow schema for one registered dataset."""
    try:
        dataset = registry["datasets"][dataset_name]
    except KeyError as exc:
        raise KeyError(f"Unknown schema dataset: {dataset_name}") from exc
    _validate_dataset(dataset_name, dataset)

    fields = []
    for field_name, definition in dataset["fields"].items():
        arrow_type = _ARROW_TYPES[definition["type"]]
        metadata = None
        if "unit" in definition:
            metadata = {b"unit": str(definition["unit"]).encode("utf-8")}
        fields.append(
            pa.field(
                field_name,
                arrow_type,
                nullable=definition["nullable"],
                metadata=metadata,
            )
        )
    return pa.schema(fields, metadata={b"dataset": dataset_name.encode("utf-8")})


def validate_table(
    table: pa.Table,
    registry: dict[str, Any],
    dataset_name: str,
    *,
    exact: bool = True,
) -> None:
    """Validate a table's field names, types and nullability against registry."""
    expected = arrow_schema_for(registry, dataset_name)
    actual_names = table.schema.names
    expected_names = expected.names

    if exact and actual_names != expected_names:
        raise SchemaRegistryError(
            f"{dataset_name} columns differ: expected {expected_names}, got {actual_names}"
        )
    missing = [name for name in expected_names if name not in actual_names]
    if missing:
        raise SchemaRegistryError(f"{dataset_name} is missing columns: {missing}")

    for field in expected:
        actual_field = table.schema.field(field.name)
        if actual_field.type != field.type:
            raise SchemaRegistryError(
                f"{dataset_name}.{field.name} type mismatch: "
                f"expected {field.type}, got {actual_field.type}"
            )
        if not field.nullable and table[field.name].null_count:
            raise SchemaRegistryError(
                f"{dataset_name}.{field.name} is non-nullable but contains nulls"
            )
