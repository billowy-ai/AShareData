from pathlib import Path

import pyarrow as pa
import pytest
import yaml

from ashare_data.schema.registry import (
    SchemaRegistryError,
    arrow_schema_for,
    load_registry,
    validate_table,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPO_ROOT / "configs" / "schemas" / "registry.yaml"


def test_registry_yaml_parses_and_contains_core_datasets() -> None:
    registry = load_registry(REGISTRY_PATH)

    assert registry["schema_registry_version"] == "1.0.0"
    assert {
        "security_master",
        "trade_calendar",
        "stock_daily",
        "corporate_actions",
        "security_events",
        "financial_statements",
        "shareholder_events",
    }.issubset(registry["datasets"])


def test_arrow_schema_maps_stock_daily_types_and_metadata() -> None:
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "stock_daily")

    assert schema.field("security_code").type == pa.string()
    assert schema.field("trade_date").type == pa.date32()
    assert schema.field("open").type == pa.float64()
    assert schema.field("volume").type == pa.int64()
    assert schema.field("collected_at").type == pa.timestamp("us", tz="UTC")
    assert schema.metadata[b"dataset"] == b"stock_daily"


def test_arrow_schema_maps_decimal_and_enum_fields() -> None:
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "corporate_actions")

    assert schema.field("cash_dividend_per_share").type == pa.decimal128(38, 10)
    assert schema.field("action_id").nullable is False


def test_validate_table_accepts_matching_table() -> None:
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "trade_calendar")
    table = pa.Table.from_arrays(
        [
            pa.array(["SH"], type=pa.string()),
            pa.array([__import__("datetime").date(2026, 1, 5)], type=pa.date32()),
            pa.array([True], type=pa.bool_()),
            pa.array(["normal"], type=pa.string()),
            pa.array(["fixture"], type=pa.string()),
            pa.array(
                [__import__("datetime").datetime(2026, 1, 5, tzinfo=__import__("datetime").timezone.utc)],
                type=pa.timestamp("us", tz="UTC"),
            ),
        ],
        schema=schema,
    )

    validate_table(table, registry, "trade_calendar")


def test_validate_table_rejects_wrong_type() -> None:
    registry = load_registry(REGISTRY_PATH)
    table = pa.table(
        {
            "security_code": ["600000.SH"],
            "trade_date": ["2026-01-05"],
        }
    )

    with pytest.raises(SchemaRegistryError, match="columns differ|type mismatch"):
        validate_table(table, registry, "stock_daily")


def test_registry_rejects_missing_primary_key_field(tmp_path: Path) -> None:
    malformed = {
        "schema_registry_version": "1.0.0",
        "datasets": {
            "broken": {
                "primary_key": ["missing"],
                "fields": {
                    "id": {"type": "string", "nullable": False},
                },
            }
        },
    }
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(malformed), encoding="utf-8")

    with pytest.raises(SchemaRegistryError, match="primary_key fields are missing"):
        load_registry(path)


def test_registry_rejects_unsupported_type(tmp_path: Path) -> None:
    malformed = {
        "schema_registry_version": "1.0.0",
        "datasets": {
            "broken": {
                "primary_key": ["id"],
                "fields": {"id": {"type": "unknown_type", "nullable": False}},
            }
        },
    }
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(malformed), encoding="utf-8")

    with pytest.raises(SchemaRegistryError, match="Unsupported Arrow logical type"):
        load_registry(path)
