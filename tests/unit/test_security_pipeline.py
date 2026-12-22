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


def test_baostock_adapter_queries_only_requested_symbol_and_logs_out(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.security_master import fetch_baostock_security

    calls = []
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["code", "code_name", "ipoDate", "outDate", "type", "status"]
        def __init__(self):
            self.index = -1
        def next(self):
            self.index += 1
            return self.index == 0
        def get_row_data(self):
            return ["sh.600000", "浦发银行", "1999-11-10", "", "1", "1"]

    def query_stock_basic(*, code):
        calls.append(code)
        return Result()

    module = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_stock_basic=query_stock_basic,
        logout=lambda: calls.append("logout"),
    )
    monkeypatch.setitem(sys.modules, "baostock", module)

    row = fetch_baostock_security("600000.SH")
    assert calls == ["sh.600000", "logout"]
    assert row["代码"] == "600000"
    assert row["名称"] == "浦发银行"
    assert row["上市时间"] == "1999-11-10"
    assert row["状态"] == "1"


def test_baostock_single_symbol_runs_through_normalized_pipeline():
    from ashare_data.collection.security_master import SecurityMasterCollector, fetch_baostock_security

    collector = SecurityMasterCollector(
        "baostock", lambda code: {
            "代码": code.split(".")[0], "名称": "浦发银行",
            "上市时间": "1999-11-10", "退市时间": "", "状态": "1",
        },
        {"code": "代码"},
    )
    req = CollectionRequest(
        "baostock", "security_master", "baostock-sample",
        security_codes=("600000.SH",),
    )
    rows = list(collector.collect(req))
    validator = QualityValidator(ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml")
    columns = {
        "code": "代码", "name": "名称", "list_date": "上市时间",
        "delisting_date": "退市时间", "status": "状态",
    }
    table, report = build_security_table(
        rows, source="baostock", columns=columns,
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="baostock-sample", collected_at=NOW,
    )
    assert report.passed
    assert table.num_rows == 1
    assert table["security_code"][0].as_py() == "600000.SH"
    assert table["security_name"][0].as_py() == "浦发银行"
    assert table["list_status"][0].as_py() == "listed"


def test_efinance_adapter_queries_exactly_one_code_and_maps_record(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.security_master import fetch_efinance_security
    calls = []
    class Series(dict):
        def to_dict(self):
            return dict(self)
    def get_base_info(code):
        calls.append(code)
        return Series({"股票代码": "600000", "股票名称": "浦发银行", "所处行业": "银行"})
    monkeypatch.setitem(sys.modules, "efinance",
        SimpleNamespace(stock=SimpleNamespace(get_base_info=get_base_info)))
    row = fetch_efinance_security("600000.SH")
    assert calls == ["600000"]
    assert row == {"代码": "600000", "名称": "浦发银行", "行业": "银行"}


def test_efinance_adapter_rejects_mismatched_code(monkeypatch):
    import sys
    from types import SimpleNamespace
    from ashare_data.collection.security_master import fetch_efinance_security
    monkeypatch.setitem(sys.modules, "efinance", SimpleNamespace(
        stock=SimpleNamespace(get_base_info=lambda code: {
            "股票代码": "000001", "股票名称": "平安银行"})))
    with pytest.raises(ValueError, match="does not match"):
        fetch_efinance_security("600000.SH")


def test_efinance_record_normalizes_without_inventing_lifecycle_dates():
    from ashare_data.collection.security_master import normalize_record
    normalized = normalize_record(
        {"security_code": "600000.SH", "代码": "600000", "名称": "浦发银行"},
        source="efinance", columns={"code": "代码", "name": "名称"},
        collected_at=NOW,
    )
    assert normalized["source"] == "efinance"
    assert normalized["security_code"] == "600000.SH"
    assert normalized["list_date"] is None
    assert normalized["list_status"] == "unknown"


def test_efinance_source_is_registered_with_supported_status():
    from ashare_data.metadata.source_registry import load_source_registry, source_by_id
    registry = load_source_registry(ROOT / "configs/sources/registry.yaml")
    assert source_by_id(registry, "efinance")["status"] == "configured"
    assert source_by_id(registry, "baostock")["status"] == "configured"
