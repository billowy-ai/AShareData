from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ashare_data.quality import QualityValidator, write_quality_report
from ashare_data.schema import arrow_schema_for, load_registry

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "configs/schemas/registry.yaml"
RULES_PATH = ROOT / "configs/quality/rules.yaml"


def _table(*, duplicate=False, invalid=False):
    registry = load_registry(SCHEMA_PATH)
    schema = arrow_schema_for(registry, "stock_daily")
    codes = ["600000.SH", "600000.SH" if duplicate else "000001.SZ"]
    dates = [date(2026, 12, 17), date(2026, 12, 17) if duplicate else date(2026, 12, 18)]
    opens = [10.0, 12.0]
    highs = [9.0 if invalid else 11.0, 13.0]
    lows = [10.5 if invalid else 9.5, 11.5]
    closes = [10.2, 12.5]
    volumes = [-100 if invalid else 1000, 2000]
    values = {
        "security_code": pa.array(codes, type=pa.string()),
        "trade_date": pa.array(dates, type=pa.date32()),
        "open": pa.array(opens, type=pa.float64()),
        "high": pa.array(highs, type=pa.float64()),
        "low": pa.array(lows, type=pa.float64()),
        "close": pa.array(closes, type=pa.float64()),
        "volume": pa.array(volumes, type=pa.int64()),
        "turnover": pa.array([10000.0, 25000.0], type=pa.float64()),
        "source": pa.array(["akshare", "akshare"], type=pa.string()),
        "source_record_id": pa.array([None, None], type=pa.string()),
        "collected_at": pa.array([
            datetime(2026, 12, 18, tzinfo=timezone.utc),
            datetime(2026, 12, 18, tzinfo=timezone.utc),
        ], type=pa.timestamp("us", tz="UTC")),
    }
    return pa.Table.from_pydict(values, schema=schema)


def _validator():
    return QualityValidator(SCHEMA_PATH, RULES_PATH)


def test_valid_stock_daily_passes_schema_key_ranges_and_ohlc():
    report = _validator().validate_table(
        "stock_daily", _table(), run_id="valid-run",
        expected_start_date=date(2026, 12, 17), expected_end_date=date(2026, 12, 18),
    )
    assert report.passed is True
    assert report.row_count == 2
    assert report.to_dict()["quality_rules_version"] == "2.1.0"
    assert all(check.passed for check in report.checks)


def test_quality_report_detects_duplicate_primary_keys():
    report = _validator().validate_table("stock_daily", _table(duplicate=True), run_id="duplicate-run")
    check = next(item for item in report.checks if item.check_id == "primary_key_unique")
    assert report.passed is False
    assert check.violations == 1


def test_quality_report_detects_numeric_and_ohlc_violations():
    report = _validator().validate_table("stock_daily", _table(invalid=True), run_id="invalid-run")
    assert report.passed is False
    assert not next(item for item in report.checks if item.check_id == "range:volume").passed
    assert not next(item for item in report.checks if item.check_id == "ohlc_consistency").passed


def test_quality_report_handles_wrong_physical_type_without_crashing():
    table = _table()
    volume_index = table.schema.get_field_index("volume")
    malformed = table.set_column(volume_index, "volume", pa.array(["1000", "2000"], type=pa.string()))
    report = _validator().validate_table("stock_daily", malformed, run_id="wrong-type-run")
    assert report.passed is False
    assert not next(item for item in report.checks if item.check_id == "schema_contract").passed
    assert not next(item for item in report.checks if item.check_id == "range:volume").passed


def test_quality_report_checks_requested_date_range():
    report = _validator().validate_table(
        "stock_daily", _table(), run_id="date-run",
        expected_start_date=date(2026, 12, 18), expected_end_date=date(2026, 12, 18),
    )
    check = next(item for item in report.checks if item.check_id == "date_range")
    assert check.violations == 1
    assert report.passed is False


def test_quality_report_detects_empty_dataset():
    empty = _table().slice(0, 0)
    report = _validator().validate_table("stock_daily", empty, run_id="empty-run")
    assert report.passed is False
    assert not next(item for item in report.checks if item.check_id == "non_empty").passed


def test_validate_parquet_and_persist_immutable_report(tmp_path):
    table = _table()
    parquet_path = tmp_path / "stock_daily.parquet"
    pq.write_table(table, parquet_path)
    report = _validator().validate_parquet("stock_daily", parquet_path, run_id="parquet-run")
    target = write_quality_report(report, tmp_path / "reports")
    assert target.exists()
    assert '"passed": true' in target.read_text(encoding="utf-8")
    changed = _validator().validate_table("stock_daily", table, run_id="parquet-run")
    assert write_quality_report(changed, tmp_path / "reports") == target
    different = _validator().validate_table("stock_daily", _table(invalid=True), run_id="parquet-run")
    with pytest.raises(FileExistsError, match="different validation results"):
        write_quality_report(different, tmp_path / "reports")


def test_quality_validator_rejects_unknown_rule_dataset(tmp_path):
    rules = tmp_path / "rules.yaml"
    rules.write_text(
        'quality_rules_version: "1.0.0"\ndatasets:\n  missing_dataset: {}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown schema dataset"):
        QualityValidator(SCHEMA_PATH, rules)
