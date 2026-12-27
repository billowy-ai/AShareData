from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow as pa
import pytest
import yaml

from ashare_data.schema.registry import SchemaRegistryError, arrow_schema_for, load_registry, validate_table

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPO_ROOT / "configs" / "schemas" / "registry.yaml"


def test_registry_yaml_parses_and_contains_core_datasets():
    registry = load_registry(REGISTRY_PATH)
    import re
    assert re.fullmatch(r"\d+\.\d+\.\d+", registry["schema_registry_version"])
    assert {"security_master", "trade_calendar", "stock_daily", "index_daily", "index_master", "security_event_announcements",
            "corporate_actions", "security_events", "financial_statements",
            "shareholder_events", "index_constituent_snapshots", "concept_master",
            "concept_member_snapshots", "concept_members", "concept_membership_observations",
            "shareholder_market_activity", "security_lifecycle_intervals"}.issubset(registry["datasets"])


def test_arrow_schema_maps_stock_daily_types_and_metadata():
    schema = arrow_schema_for(load_registry(REGISTRY_PATH), "stock_daily")
    assert schema.field("security_code").type == pa.string()
    assert schema.field("trade_date").type == pa.date32()
    assert schema.field("open").type == pa.float64()
    assert schema.field("volume").type == pa.int64()
    assert schema.field("collected_at").type == pa.timestamp("us", tz="UTC")
    assert schema.metadata[b"dataset"] == b"stock_daily"
    assert schema.field("open").metadata[b"logical_type"] == b"decimal_or_float64"


def test_arrow_schema_maps_decimal_unit_and_enum_metadata():
    schema = arrow_schema_for(load_registry(REGISTRY_PATH), "corporate_actions")
    assert schema.field("cash_dividend_per_share").type == pa.decimal128(38, 10)
    assert schema.field("cash_dividend_per_share").metadata[b"unit"] == b"CNY/share"
    assert schema.field("action_id").nullable is False


def test_validate_table_accepts_matching_table_and_enum():
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "trade_calendar")
    table = pa.Table.from_arrays([
        pa.array(["CN"], type=pa.string()), pa.array([date(2026, 1, 5)], type=pa.date32()),
        pa.array([True], type=pa.bool_()), pa.array(["fixture"], type=pa.string()),
        pa.array([datetime(2026, 1, 5, tzinfo=timezone.utc)], type=pa.timestamp("us", tz="UTC")),
    ], schema=schema)
    validate_table(table, registry, "trade_calendar")


def test_validate_table_rejects_enum_value():
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "trade_calendar")
    table = pa.Table.from_arrays([
        pa.array(["XX"]), pa.array([date(2026, 1, 5)], type=pa.date32()),
        pa.array([True]), pa.array(["fixture"]),
        pa.array([datetime(2026, 1, 5, tzinfo=timezone.utc)], type=pa.timestamp("us", tz="UTC")),
    ], schema=schema)
    with pytest.raises(SchemaRegistryError, match="outside enum"):
        validate_table(table, registry, "trade_calendar")


@pytest.mark.parametrize("malformed, message", [
    ({"schema_registry_version": "1.0.0", "datasets": {"bad-name": {}}}, "Invalid dataset name"),
    ({"schema_registry_version": "1.0.0", "datasets": {"broken": {"layer": "NORMALIZED", "primary_key": ["id", "id"], "fields": {"id": {"type": "string", "nullable": False}}}}}, "primary_key contains duplicates"),
    ({"schema_registry_version": "1.0.0", "datasets": {"broken": {"layer": "NORMALIZED", "primary_key": ["id"], "fields": {"id": {"type": "string", "nullable": True}}}}}, "must be non-nullable"),
    ({"schema_registry_version": "1.0.0", "datasets": {"broken": {"layer": "NORMALIZED", "primary_key": ["id"], "fields": {"id": {"type": "unknown_type", "nullable": False}}}}}, "Unsupported Arrow logical type"),
])
def test_registry_rejects_invalid_contracts(tmp_path, malformed, message):
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(malformed), encoding="utf-8")
    with pytest.raises(SchemaRegistryError, match=message):
        load_registry(path)


def test_registry_rejects_duplicate_yaml_keys(tmp_path):
    path = tmp_path / "registry.yaml"
    path.write_text('schema_registry_version: "1.0.0"\ndatasets:\n  item: {layer: NORMALIZED, primary_key: [id], fields: {id: {type: string, nullable: false}}}\n  item: {layer: NORMALIZED, primary_key: [id], fields: {id: {type: string, nullable: false}}}\n', encoding="utf-8")
    with pytest.raises(SchemaRegistryError, match="Duplicate YAML mapping key"):
        load_registry(path)


def test_validate_table_rejects_missing_non_nullable_value():
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "trade_calendar")
    arrays = [pa.array(["CN"]), pa.array([date(2026, 1, 5)], type=pa.date32()),
              pa.array([True]), pa.array([None]),
              pa.array([datetime(2026, 1, 5, tzinfo=timezone.utc)], type=pa.timestamp("us", tz="UTC"))]
    table = pa.Table.from_arrays(arrays, schema=schema)
    with pytest.raises(SchemaRegistryError, match="non-nullable"):
        validate_table(table, registry, "trade_calendar")


def test_unknown_dataset_fails_clearly():
    with pytest.raises(KeyError, match="Unknown schema dataset"):
        arrow_schema_for(load_registry(REGISTRY_PATH), "not_registered")


def test_arrow_schema_maps_index_constituent_snapshot_contract():
    schema = arrow_schema_for(load_registry(REGISTRY_PATH), "index_constituent_snapshots")
    assert schema.names == [
        "index_code", "snapshot_date", "source_update_date", "security_code",
        "security_name", "weight", "weight_unit", "source", "collected_at",
    ]
    assert schema.field("snapshot_date").type == pa.date32()
    assert schema.field("source_update_date").nullable is True
    assert schema.field("weight").type == pa.decimal128(38, 10)
    assert schema.field("collected_at").type == pa.timestamp("us", tz="UTC")


def test_arrow_schema_maps_concept_snapshot_contract():
    schema = arrow_schema_for(load_registry(REGISTRY_PATH), "concept_member_snapshots")
    assert schema.names == [
        "taxonomy", "taxonomy_version", "concept_code", "member_code",
        "snapshot_date", "source_update_date", "source", "source_record_id",
        "available_at", "collected_at",
    ]
    assert schema.field("snapshot_date").type == pa.date32()
    assert schema.field("available_at").type == pa.timestamp("us", tz="UTC")



def test_arrow_schema_maps_cninfo_event_announcement_candidates():
    schema = arrow_schema_for(load_registry(REGISTRY_PATH), "security_event_announcements")
    assert schema.names == [
        "announcement_id", "security_code", "announcement_title", "announcement_date",
        "announced_at", "query_category", "source", "source_record_id", "source_org_id",
        "source_url", "document_url", "query_start_date", "query_end_date", "collected_at",
    ]
    assert schema.field("announcement_date").type == pa.date32()
    assert schema.field("announced_at").type == pa.timestamp("us", tz="UTC")
    assert schema.field("query_category").metadata[b"enum"].startswith("风险提示".encode("utf-8"))
    assert schema.field("document_url").nullable is True



def test_collection_scripts_do_not_pin_stale_schema_registry_versions():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    pattern = re.compile(r"""schema_registry_version\s*=\s*["']\d+\.\d+\.\d+["']""")
    offenders = []
    for path in sorted((root / "scripts").glob("*.py")):
        if pattern.search(path.read_text(encoding="utf-8")):
            offenders.append(path.relative_to(root).as_posix())
    assert offenders == [], f"collector scripts must load schema version dynamically: {offenders}"



def test_arrow_schema_maps_security_lifecycle_interval_contract():
    registry = load_registry(REGISTRY_PATH)
    schema = arrow_schema_for(registry, "security_lifecycle_intervals")
    assert schema.names == [
        "event_id", "security_code", "lifecycle_type", "valid_from",
        "valid_to", "source", "source_record_id", "valid_to_evidence_json",
    ]
    assert schema.field("valid_from").type == pa.date32()
    assert schema.field("valid_to").nullable is True
    assert schema.field("lifecycle_type").metadata[b"enum"] == b"listing|delisting|termination"
    assert schema.field("valid_to_evidence_json").nullable is False
