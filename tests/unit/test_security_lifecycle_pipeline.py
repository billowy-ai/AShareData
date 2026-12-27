import pandas as pd


def test_baostock_lifecycle_collects_requested_delisted_codes_and_logs_out():
    from types import SimpleNamespace
    from ashare_data.collection.lifecycle import BaoStockLifecycleCollector
    from ashare_data.collection.protocol import CollectionRequest

    class Result:
        error_code, error_msg = "0", "success"
        fields = ["code", "type", "ipoDate", "outDate"]
        def __init__(self, code):
            self.code = code
            self.done = False
        def next(self):
            if self.done:
                return False
            self.done = True
            return True
        def get_row_data(self):
            return [self.code, "1", "1997-06-12", "2014-06-05"]

    class API:
        calls = []
        logged_out = False
        def login(self):
            return SimpleNamespace(error_code="0", error_msg="success")
        def query_stock_basic(self, *, code):
            self.calls.append(code)
            return Result(code)
        def logout(self):
            self.logged_out = True

    api = API()
    request = CollectionRequest("baostock", "security_lifecycle_source", "test",
                                security_codes=("600087.SH",))
    rows = list(BaoStockLifecycleCollector(api).collect(request))
    assert api.calls == ["sh.600087"] and api.logged_out
    assert rows[0]["outDate"] == "2014-06-05"


def test_baostock_lifecycle_rejects_duplicate_codes_before_login():
    import pytest
    from ashare_data.collection.lifecycle import BaoStockLifecycleCollector
    from ashare_data.collection.protocol import CollectionRequest

    with pytest.raises(ValueError, match="duplicate"):
        request = CollectionRequest("baostock", "security_lifecycle_source", "test",
                                    security_codes=("600087.SH", "600087.SH"))
        list(BaoStockLifecycleCollector(object()).collect(request))


def test_akshare_delisting_collector_preserves_native_rows_and_endpoint_metadata():
    from ashare_data.collection.lifecycle import AKShareDelistingCollector
    from ashare_data.collection.protocol import CollectionRequest

    collector = AKShareDelistingCollector(
        sh_fetch=lambda **kwargs: pd.DataFrame([{
            "公司代码": "600001", "公司简称": "邯郸钢铁",
            "上市日期": "1998-01-22", "终止上市日期": "2009-12-29",
        }]),
        sz_fetch=lambda **kwargs: pd.DataFrame([{
            "证券代码": "000003", "证券简称": "PT金田A",
            "上市日期": "1991-01-14", "终止上市日期": "2002-06-14",
        }]),
    )
    request = CollectionRequest("akshare", "security_lifecycle_source", "ak-lifecycle")
    rows = list(collector.collect(request))
    assert len(rows) == 2
    assert rows[0]["_exchange"] == "SH"
    assert rows[1]["_source_endpoint"] == "stock_info_sz_delist"


def test_akshare_delisting_adapter_excludes_b_shares_and_normalizes_a_shares():
    from datetime import date
    from ashare_data.security_lifecycle import build_akshare_delisting_events

    sh = build_akshare_delisting_events({
        "_exchange": "SH", "_source_endpoint": "stock_info_sh_delist",
        "公司代码": "600001", "上市日期": "1998-01-22",
        "暂停上市日期": "2009-12-29",
    })
    b_share = build_akshare_delisting_events({
        "_exchange": "SH", "_source_endpoint": "stock_info_sh_delist",
        "公司代码": "900901", "上市日期": "1995-07-27",
        "暂停上市日期": "2016-12-16",
    })
    sz = build_akshare_delisting_events({
        "_exchange": "SZ", "_source_endpoint": "stock_info_sz_delist",
        "证券代码": "000003", "上市日期": "1991-01-14",
        "终止上市日期": "2002-06-14",
    })
    assert [row["event_type"] for row in sh] == ["listing"]
    assert sh[0]["event_date"] == date(1998, 1, 22)
    assert b_share == []
    assert sz[-1]["security_code"] == "000003.SZ"


def test_lifecycle_publisher_persists_parquet_manifest_and_raw_lineage(tmp_path):
    from datetime import datetime, timezone
    from pathlib import Path
    from ashare_data.metadata import MetadataCatalog, build_manifest, file_record, write_manifest
    from ashare_data.quality.validator import QualityValidator
    from ashare_data.security_pipeline import (
        build_lifecycle_event_table, publish_lifecycle_event_dataset,
    )

    root = Path(__file__).resolve().parents[2]
    data_root = tmp_path / "data"
    raw_root = data_root / "raw"
    raw_file = raw_root / "baostock" / "security_lifecycle_source" / "raw.jsonl"
    raw_file.parent.mkdir(parents=True)
    raw_file.write_text('{"code":"sh.600001","type":"1","ipoDate":"1998-01-22","outDate":"2009-12-29"}\\n', encoding="utf-8")
    manifest = build_manifest(
        dataset_name="raw_security_lifecycle_source", dataset_version="1.0.0",
        layer="RAW", source_id="baostock", collected_at=datetime.now(timezone.utc),
        run_id="raw-lifecycle", schema_registry_version="1.9.0", code_version="test",
        files=[file_record(raw_file, root=raw_root)], row_count=1,
    )
    manifest_dir = tmp_path / "manifests"
    manifest_path = write_manifest(manifest, manifest_dir)
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report, conflicts = build_lifecycle_event_table({
        "baostock": [{
            "code": "sh.600001", "type": "1",
            "ipoDate": "1998-01-22", "outDate": "2009-12-29",
        }],
    }, registry_path=root / "configs/schemas/registry.yaml",
       validator=validator, run_id="publish-lifecycle")
    with MetadataCatalog(":memory:") as catalog:
        catalog.register_source_registry({
            "sources": [{
                "source_id": "baostock", "name": "BaoStock",
                "source_type": "python_library", "status": "configured",
                "priority": 3, "domains": ["lifecycle"], "notes": "",
            }]
        })
        catalog.register_manifest(manifest, manifest_path=manifest_path)
        result, result_path = publish_lifecycle_event_dataset(
            table, path=data_root / "normalized/security_lifecycle_events/publish-lifecycle.parquet",
            data_root=data_root, manifest_root=manifest_dir, catalog=catalog,
            run_id="publish-lifecycle", schema_registry_version="1.9.0",
            code_version="test", quality_report=report,
            parent_manifest_ids=[manifest.manifest_id],
            parameters={"date_conflicts": conflicts},
        )
        assert result.row_count == 2
        assert result.parent_manifest_ids == (manifest.manifest_id,)
        assert catalog.lineage(result.manifest_id) == [manifest.manifest_id]


def test_baostock_adapter_excludes_b_share_rows():
    from ashare_data.security_lifecycle import build_baostock_lifecycle_events

    assert build_baostock_lifecycle_events({
        "code": "sh.900901", "type": "1",
        "ipoDate": "1995-07-27", "outDate": "2016-12-16",
    }) == []
