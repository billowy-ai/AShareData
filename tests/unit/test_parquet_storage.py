from datetime import date
from decimal import Decimal
from pathlib import Path

import polars as pl
import pyarrow as pa
import pytest

from ashare_data.storage.parquet import (
    read_parquet,
    scan_parquet,
    validate_parquet,
    write_parquet,
)


def sample_table() -> pa.Table:
    return pa.table(
        {
            "security_code": ["600000.SH", "000001.SZ"],
            "trade_date": pa.array(
                [date(2026, 12, 17), date(2026, 12, 18)], type=pa.date32()
            ),
            "close": pa.array([Decimal("10.25"), Decimal("12.50")], type=pa.decimal128(12, 2)),
            "volume": pa.array([1000, 2000], type=pa.int64()),
        }
    )


def test_write_read_parquet_round_trip(tmp_path: Path) -> None:
    table = sample_table()
    path = write_parquet(table, tmp_path / "sample.parquet")
    actual = read_parquet(path)

    assert actual.equals(table)
    info = validate_parquet(path, expected_schema=table.schema)
    assert info.rows == 2
    assert info.columns == tuple(table.schema.names)
    assert info.compression == "zstd"


def test_write_parquet_accepts_record_batch(tmp_path: Path) -> None:
    batch = sample_table().to_batches()[0]
    path = write_parquet(batch, tmp_path / "batch.parquet")

    assert read_parquet(path).equals(pa.Table.from_batches([batch]))


def test_write_parquet_rejects_unsupported_input(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="pyarrow.Table or pyarrow.RecordBatch"):
        write_parquet("not-arrow-data", tmp_path / "invalid.parquet")  # type: ignore[arg-type]


def test_read_parquet_selects_requested_columns(tmp_path: Path) -> None:
    path = write_parquet(sample_table(), tmp_path / "sample.parquet")

    actual = read_parquet(path, columns=["security_code", "close"])

    assert actual.column_names == ["security_code", "close"]
    assert actual.num_rows == 2


def test_read_parquet_passes_empty_column_selection(tmp_path: Path) -> None:
    path = write_parquet(sample_table(), tmp_path / "sample.parquet")

    actual = read_parquet(path, columns=[])

    assert actual.num_columns == 0


def test_write_parquet_does_not_overwrite_by_default(tmp_path: Path) -> None:
    path = tmp_path / "sample.parquet"
    write_parquet(sample_table(), path)

    with pytest.raises(FileExistsError):
        write_parquet(sample_table(), path)


def test_write_parquet_can_explicitly_overwrite(tmp_path: Path) -> None:
    path = tmp_path / "sample.parquet"
    write_parquet(sample_table(), path)
    replacement = pa.table({"value": pa.array([1, 2, 3], type=pa.int64())})

    write_parquet(replacement, path, overwrite=True)

    assert read_parquet(path).equals(replacement)


def test_validate_parquet_rejects_schema_mismatch(tmp_path: Path) -> None:
    path = write_parquet(sample_table(), tmp_path / "sample.parquet")
    wrong_schema = pa.schema([("other", pa.string())])

    with pytest.raises(ValueError, match="schema mismatch"):
        validate_parquet(path, expected_schema=wrong_schema)


def test_polars_lazy_scan_reads_parquet(tmp_path: Path) -> None:
    path = write_parquet(sample_table(), tmp_path / "sample.parquet")
    result = scan_parquet(path).select("security_code", "close").collect()

    assert isinstance(result, pl.DataFrame)
    assert result.height == 2
    assert result["security_code"].to_list() == ["600000.SH", "000001.SZ"]


def test_storage_package_lazy_parquet_export():
    from ashare_data.storage import read_parquet as exported_read_parquet

    assert exported_read_parquet is read_parquet
