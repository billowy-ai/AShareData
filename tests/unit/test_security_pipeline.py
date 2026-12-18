from datetime import datetime, timezone
from pathlib import Path
import pytest
from ashare_data.collection.security_master import SecurityMasterCollector
from ashare_data.collection import CollectionRequest
from ashare_data.security_pipeline import build_security_table, publish_security_table
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[2]
COLS = {"code": "代码", "name": "名称"}
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def request(codes):
    return CollectionRequest("akshare", "security_master", "sample", security_codes=tuple(codes))


def test_collector_bounds_and_scope():
    collector = SecurityMasterCollector("akshare", lambda code: {"代码": code.split(".")[0], "名称": "样本"}, COLS)
    rows = list(collector.collect(request(["600000.SH"])))
    assert rows[0]["security_code"] == "600000.SH"
    with pytest.raises(ValueError):
        list(collector.collect(request([])))
    wrong = SecurityMasterCollector("akshare", lambda code: {"代码": "000001"}, COLS)
    with pytest.raises(ValueError):
        list(wrong.collect(request(["600000.SH"])))


def test_pipeline(tmp_path):
    validator = QualityValidator(ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml")
    rows = [{"security_code": "600000.SH", "代码": "600000", "名称": "样本"}]
    kwargs = dict(source="akshare", columns=COLS, registry_path=ROOT / "configs/schemas/registry.yaml",
                  validator=validator, run_id="sample", collected_at=NOW)
    table, report = build_security_table(rows, **kwargs)
    assert report.passed
    assert table.num_rows == 1
    path = publish_security_table(table, tmp_path / "sample.parquet")
    assert path.exists()
    with pytest.raises(ValueError):
        build_security_table(rows * 2, **kwargs)
    with pytest.raises(ValueError):
        build_security_table(rows * 11, **kwargs)
