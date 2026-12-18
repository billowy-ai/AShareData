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


def test_publish_registers_manifest_quality_and_file_hashes(tmp_path):
    from ashare_data.metadata import MetadataCatalog, read_manifest
    from ashare_data.metadata.source_registry import load_source_registry
    from ashare_data.security_pipeline import publish_security_dataset

    validator = QualityValidator(ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml")
    rows = [{"security_code": "600000.SH", "代码": "600000", "名称": "样本"}]
    kwargs = dict(source="akshare", columns=COLS, registry_path=ROOT / "configs/schemas/registry.yaml",
                  validator=validator, run_id="publish-sample", collected_at=NOW)
    table, report = build_security_table(rows, **kwargs)
    data_root = tmp_path / "data"
    target = data_root / "normalized" / "security_master" / "sample.parquet"
    manifest_root = tmp_path / "metadata" / "manifests"
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(load_source_registry(ROOT / "configs/sources/registry.yaml"))
        manifest, manifest_path = publish_security_dataset(
            table, path=target, data_root=data_root, manifest_root=manifest_root,
            catalog=catalog, source_id="akshare", run_id="publish-sample",
            dataset_version="1.0.0", schema_registry_version="1.0.0",
            code_version="test", quality_report=report,
        )
        saved = read_manifest(manifest_path)
        assert saved.manifest_id == manifest.manifest_id
        assert saved.quality_status == "passed"
        assert len(saved.files) == 2
        assert all(item.sha256 for item in saved.files)
        assert catalog.list_manifests("security_master")[0]["manifest_id"] == manifest.manifest_id




def test_akshare_live_adapter_is_single_symbol_and_lazy(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.security_master import fetch_akshare_security

    calls = []
    class Frame:
        empty = False
        def iterrows(self):
            return iter(enumerate([
                {"item": "股票代码", "value": "600000"},
                {"item": "股票简称", "value": "浦发银行"},
                {"item": "上市时间", "value": "19991110"},
                {"item": "行业", "value": "银行"},
            ]))

    def fetch(*, symbol):
        calls.append(symbol)
        return Frame()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_individual_info_em=fetch))
    row = fetch_akshare_security("600000.SH")
    assert calls == ["600000"]
    assert row["代码"] == "600000"
    assert row["名称"] == "浦发银行"
    assert row["上市时间"] == "19991110"
    assert row["行业"] == "银行"


def test_akshare_live_adapter_rejects_mismatched_symbol(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.security_master import fetch_akshare_security

    class Frame:
        empty = False
        def iterrows(self):
            return iter(enumerate([
                {"item": "股票代码", "value": "000001"},
                {"item": "股票简称", "value": "平安银行"},
            ]))

    monkeypatch.setitem(sys.modules, "akshare",
                        SimpleNamespace(stock_individual_info_em=lambda **kwargs: Frame()))
    with pytest.raises(ValueError, match="does not match"):
        fetch_akshare_security("600000.SH")


def test_akshare_live_adapter_requires_explicit_exchange():
    from ashare_data.collection.security_master import fetch_akshare_security
    with pytest.raises(ValueError, match="exchange"):
        fetch_akshare_security("600000")
