from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts.merge_daily_bar_batches import merge_daily_bar_batch_rows


def _write(path: Path, code: str, day: date, source="tqcenter"):
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist([{
        "security_code": code, "trade_date": day, "source": source,
    }]), path)


def test_merge_batches_sorts_rows_and_preserves_source(tmp_path):
    later = tmp_path / "later.parquet"
    earlier = tmp_path / "earlier.parquet"
    _write(later, "600000.SH", date(2026, 1, 8))
    _write(earlier, "600000.SH", date(2026, 1, 6))

    rows = merge_daily_bar_batch_rows([later, earlier], source_id="tqcenter")

    assert [row["trade_date"] for row in rows] == [date(2026, 1, 6), date(2026, 1, 8)]
    assert all(row["source"] == "tqcenter" for row in rows)


def test_merge_batches_rejects_duplicate_security_date_key(tmp_path):
    first = tmp_path / "first.parquet"
    second = tmp_path / "second.parquet"
    day = date(2026, 1, 6)
    _write(first, "600000.SH", day)
    _write(second, "600000.SH", day)

    with pytest.raises(ValueError, match="duplicate stock_daily key"):
        merge_daily_bar_batch_rows([first, second], source_id="tqcenter")


def test_merge_batches_rejects_wrong_source_and_duplicate_input_path(tmp_path):
    path = tmp_path / "batch.parquet"
    _write(path, "600000.SH", date(2026, 1, 6), source="akshare")

    with pytest.raises(ValueError, match="row source"):
        merge_daily_bar_batch_rows([path], source_id="tqcenter")
    with pytest.raises(ValueError, match="duplicate Parquet"):
        merge_daily_bar_batch_rows([path, path], source_id="akshare")
