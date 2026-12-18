from datetime import datetime, timezone
from pathlib import Path

from scripts.publish_index_master import load_index_master


def test_publish_index_master_normalizes_curated_registry():
    root = Path(__file__).resolve().parents[2]
    rows = load_index_master(
        root / "configs/indexes/cn_important.yaml",
        collected_at=datetime(2026,12,18,tzinfo=timezone.utc),
    )
    assert len(rows) == 8
    assert rows[0]["market"] == "CN"
    assert rows[0]["index_code"] == "000001.SH"
    assert rows[0]["baostock_symbol"] == "sh.000001"
    assert rows[0]["index_registry_version"] == "1.0.0"
