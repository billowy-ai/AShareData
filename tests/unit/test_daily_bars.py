from datetime import date, datetime
from types import SimpleNamespace
import sys

import pytest

from ashare_data.collection.daily_bars import (
    DailyBarsCollector, _validated_scope, fetch_akshare_daily_bars,
    fetch_baostock_daily_bars, tqcenter_collector,
)
from ashare_data.collection.protocol import CollectionRequest


def request(source="akshare", codes=("600000.SH",), start=date(2026, 12, 10), end=date(2026, 12, 18)):
    return CollectionRequest(source, "stock_daily", f"{source}-daily-test",
        start_date=start, end_date=end, security_codes=codes)


def test_daily_bars_collector_normalizes_one_symbol_and_units():
    calls = []
    def fetch(code, start, end):
        calls.append((code, start, end))
        return [{"d":"2026-12-14","o":"10","h":"11","l":"9","c":"10.5","v":"12","a":"123.45"}]
    collector = DailyBarsCollector("tqcenter", fetch,
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="lot", turnover_unit="10k_CNY")
    rows = collector.collect(request("tqcenter"))
    assert len(calls) == 1 and calls[0][0] == "600000.SH"
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["volume"] == 1200 and rows[0]["turnover"] == 1234500
    assert rows[0]["close"] == 10.5


def test_daily_bars_collector_accepts_multi_symbol_and_long_ranges():
    calls = []
    def fetch(code, *_):
        calls.append(code)
        return [{"date":"2026-06-01","open":10,"high":11,"low":9,"close":10.5,"volume":100,"amount":1000}]
    collector = DailyBarsCollector("baostock", fetch,
        columns={"trade_date":"date","open":"open","high":"high","low":"low","close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share", turnover_unit="CNY")
    rows = collector.collect(request("baostock", ("600000.SH", "000001.SZ"), date(2026,1,1), date(2026,12,31)))
    assert len(rows) == 2
    assert calls == ["600000.SH", "000001.SZ"]
    with pytest.raises(TypeError, match="datetime.date"):
        _validated_scope("600000.SH", datetime(2026, 12, 1), date(2026, 12, 2))


def test_daily_bars_collector_rejects_wrong_dataset_and_out_of_range_rows():
    collector = DailyBarsCollector("baostock", lambda *_: [
        {"date":"2026-12-20","open":10,"high":11,"low":9,"close":10,"volume":1,"amount":1}],
        columns={"trade_date":"date","open":"open","high":"high","low":"low","close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share", turnover_unit="CNY")
    wrong = CollectionRequest("baostock","index_daily","wrong-dataset",
        start_date=date(2026,12,10),end_date=date(2026,12,18),security_codes=("600000.SH",))
    with pytest.raises(ValueError, match="does not match"):
        collector.collect(wrong)
    with pytest.raises(ValueError, match="outside"):
        collector.collect(request("baostock"))


def test_provider_unit_contracts_cannot_be_silently_overridden():
    with pytest.raises(ValueError, match="units must be"):
        DailyBarsCollector("baostock", lambda *_: [], columns={}, volume_unit="lot", turnover_unit="CNY")
    with pytest.raises(ValueError, match="units must be"):
        DailyBarsCollector("akshare", lambda *_: [], columns={}, volume_unit="share", turnover_unit="CNY")


def test_baostock_fetch_uses_single_symbol_daily_unadjusted_and_logs_out(monkeypatch):
    calls = {}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["date","code","open","high","low","close","volume","amount"]
        def __init__(self):
            self.rows = iter([["2026-12-14","sh.600000","10","11","9","10.5","1200","12345"]])
        def next(self):
            try:
                self.current = next(self.rows)
                return True
            except StopIteration:
                return False
        def get_row_data(self):
            return self.current
    fake = SimpleNamespace()
    fake.login = lambda: SimpleNamespace(error_code="0", error_msg="")
    def query(*args, **kwargs):
        calls["args"], calls["kwargs"] = args, kwargs
        return Result()
    fake.query_history_k_data_plus = query
    fake.logout = lambda: calls.update(logout=True)
    monkeypatch.setitem(sys.modules, "baostock", fake)
    rows = fetch_baostock_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["args"][0] == "sh.600000"
    assert calls["kwargs"] == {"start_date":"2026-12-10","end_date":"2026-12-18","frequency":"d","adjustflag":"3"}
    assert rows[0]["code"] == "sh.600000" and calls["logout"] is True


def test_baostock_rejects_wrong_returned_security_and_still_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["date","code","open","high","low","close","volume","amount"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True
            return True
        def get_row_data(self):
            return ["2026-12-14","sz.000001","10","11","9","10.5","1200","12345"]
    fake = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_history_k_data_plus=lambda *a, **k: Result(),
        logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="different security"):
        fetch_baostock_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["logout"] is True


def test_akshare_fetch_passes_exact_bounded_unadjusted_arguments(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        index = [0]
        def to_dict(self, orient):
            calls["orient"] = orient
            return [{"日期":"2026-12-14","开盘":10,"最高":11,"最低":9,"收盘":10.5,"成交量":12,"成交额":12345}]
    def hist(**kwargs):
        calls["kwargs"] = kwargs
        return Frame()
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist_em=hist))
    rows = fetch_akshare_daily_bars("600000.SH", date(2026,12,10), date(2026,12,18))
    assert calls["kwargs"] == {"symbol":"600000","period":"daily","start_date":"20261210","end_date":"20261218","adjust":""}
    assert calls["orient"] == "records" and rows[0]["成交量"] == 12


def test_akshare_accepts_historical_response_over_ten_rows(monkeypatch):
    frame = SimpleNamespace(empty=False,index=list(range(250)),to_dict=lambda **_: [{"日期":"2026-01-01"}] * 250)
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist_em=lambda **_: frame))
    assert len(fetch_akshare_daily_bars("600000.SH", date(2026,1,1), date(2026,12,31))) == 250


def test_tqcenter_adapter_is_injected_without_desktop_client():
    calls = []
    def injected(code, start, end):
        calls.append((code,start,end))
        return [{"dt":"2026-12-14","o":10,"h":11,"l":9,"c":10.5,"v":100,"a":1000}]
    collector = tqcenter_collector(injected,
        columns={"trade_date":"dt","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="share",turnover_unit="CNY")
    rows = collector.collect(request("tqcenter"))
    assert rows[0]["source"] == "tqcenter"
    assert len(calls) == 1 and calls[0][0] == "600000.SH"


def test_daily_bars_normalization_publishes_parquet_manifest_and_duckdb(tmp_path):
    from pathlib import Path
    from datetime import datetime, timezone
    from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
    from ashare_data.metadata import MetadataCatalog
    from ashare_data.metadata.source_registry import load_source_registry
    from ashare_data.quality.validator import QualityValidator
    from ashare_data.market_data import normalize_stock_daily

    root = Path(__file__).resolve().parents[2]
    raw = [{
        "date": "2026-12-14", "open": "10", "high": "11", "low": "9",
        "close": "10.5", "volume": "1200", "amount": "12345",
    }]
    rows = normalize_stock_daily(
        raw, security="600000.SH", source="baostock",
        collected_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
        start_date=date(2026, 12, 14), end_date=date(2026, 12, 14),
        columns={"trade_date":"date","open":"open","high":"high","low":"low",
                 "close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share", turnover_unit="CNY", adjustment="none", max_rows=10,
    )
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report = build_dataset_table(
        rows, dataset_name="stock_daily",
        registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id="daily-bars-publish-test", max_rows=10,
        expected_start_date=date(2026, 12, 14),
        expected_end_date=date(2026, 12, 14),
    )
    data_root = tmp_path / "data"
    target = data_root / "normalized/market/stock_daily/sample.parquet"
    with MetadataCatalog(tmp_path / "catalog.duckdb") as catalog:
        catalog.register_source_registry(
            load_source_registry(root / "configs/sources/registry.yaml")
        )
        manifest, manifest_path = publish_dataset(
            table, dataset_name="stock_daily", path=target,
            data_root=data_root, manifest_root=tmp_path / "manifests",
            catalog=catalog, source_id="baostock",
            run_id="daily-bars-publish-test", dataset_version="1.0.0",
            schema_registry_path=root / "configs/schemas/registry.yaml",
            code_version="test", quality_report=report,
            min_date=date(2026, 12, 14), max_date=date(2026, 12, 14),
        )
        assert target.exists() and manifest_path.exists()
        assert manifest.layer == "NORMALIZED" and manifest.row_count == 1
        assert catalog.list_manifests("stock_daily")[0]["manifest_id"] == manifest.manifest_id


def test_raw_daily_bars_collector_preserves_source_fields_and_adds_scope_identity():
    from ashare_data.collection.daily_bars import RawDailyBarsCollector

    source_row = {
        "日期": "2026-12-14", "开盘": "10", "最高": "11", "最低": "9",
        "收盘": "10.5", "成交量": "12", "成交额": "12345",
    }
    collector = RawDailyBarsCollector(
        "akshare", lambda *_: [dict(source_row, date_marker="untouched")],
        date_column="日期",
    )
    rows = list(collector.collect(request("akshare")))
    assert len(rows) == 1
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["trade_date"] == "2026-12-14"
    assert rows[0]["日期"] == source_row["日期"]
    assert rows[0]["成交量"] == "12"
    assert rows[0]["date_marker"] == "untouched"


def test_raw_daily_bars_collector_rejects_out_of_range_and_empty_responses():
    from ashare_data.collection.daily_bars import RawDailyBarsCollector

    collector = RawDailyBarsCollector(
        "akshare", lambda *_: [{"日期": "2026-12-20"}], date_column="日期",
    )
    with pytest.raises(ValueError, match="invalid/out-of-range"):
        list(collector.collect(request("akshare")))
    empty = RawDailyBarsCollector("akshare", lambda *_: [], date_column="日期")
    with pytest.raises(ValueError, match="no daily bars"):
        list(empty.collect(request("akshare")))



@pytest.mark.parametrize("field,value", [
    ("open", "nan"),
    ("high", "NaN"),
    ("low", float("inf")),
    ("close", float("-inf")),
    ("volume", "nan"),
    ("turnover", float("inf")),
    ("open", True),
])
def test_daily_bars_reject_non_finite_and_boolean_numeric_values(field, value):
    from datetime import timezone
    from ashare_data.market_data import normalize_stock_daily

    names = {"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"}
    row = {"d":"2026-12-14","o":10,"h":11,"l":9,"c":10.5,"v":100,"a":1000}
    row[{"open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"}[field]] = value
    with pytest.raises(ValueError, match="finite|boolean"):
        normalize_stock_daily(
            [row], security="600000.SH", source="tqcenter",
            collected_at=datetime(2026,12,18,tzinfo=timezone.utc),
            start_date=date(2026,12,14), end_date=date(2026,12,14),
            columns=names, volume_unit="share", turnover_unit="CNY",
        )


def test_daily_bars_rejects_naive_or_non_datetime_collection_timestamp():
    from ashare_data.market_data import normalize_stock_daily

    kwargs = dict(
        records=[{"d":"2026-12-14","o":10,"h":11,"l":9,"c":10.5,"v":100,"a":1000}],
        security="600000.SH", source="tqcenter",
        start_date=date(2026,12,14), end_date=date(2026,12,14),
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="share", turnover_unit="CNY",
    )
    with pytest.raises(ValueError, match="timezone aware"):
        normalize_stock_daily(collected_at=datetime(2026,12,18), **kwargs)
    with pytest.raises(TypeError, match="datetime"):
        normalize_stock_daily(collected_at="2026-12-18T00:00:00Z", **kwargs)



def test_daily_bars_source_reconciliation_matches_after_unit_normalization():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    base = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10.0,"high":11.0,"low":9.0,"close":10.5,
        "volume":1200,"turnover":12345.0,
    }
    rows = reconcile_stock_daily_sources({
        "baostock":[dict(base, source="baostock")],
        "akshare":[dict(base, source="akshare", close=10.50, turnover=12345)],
        "tqcenter":[dict(base, source="tqcenter")],
    })
    assert rows == [{
        "security_code":"600000.SH",
        "trade_date":date(2026,12,14),
        "source_ids":["akshare","baostock","tqcenter"],
        "comparison_status":"matched",
        "field_differences":[],
    }]


def test_daily_bars_source_reconciliation_reports_conflicts_without_winner():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    common = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10,"high":11,"low":9,"close":10.5,"volume":1200,"turnover":12345,
    }
    rows = reconcile_stock_daily_sources({
        "baostock":[dict(common, source="baostock")],
        "akshare":[dict(common, source="akshare", volume=1201, turnover=13000)],
    })
    assert rows[0]["comparison_status"] == "mismatch"
    assert [item["field"] for item in rows[0]["field_differences"]] == ["volume","turnover"]
    assert rows[0]["source_ids"] == ["akshare","baostock"]


def test_daily_bars_source_reconciliation_keeps_single_source_observations():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    row = {
        "security_code":"000001.SZ", "trade_date":date(2026,12,14),
        "open":10,"high":11,"low":9,"close":10.5,"volume":100,"turnover":1000,
    }
    report = reconcile_stock_daily_sources({"tqcenter":[dict(row, source="tqcenter")]})
    assert report[0]["comparison_status"] == "single_source"


def test_daily_bars_source_reconciliation_rejects_duplicate_and_source_mismatch():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    row = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10,"high":11,"low":9,"close":10.5,"volume":100,"turnover":1000,
    }
    with pytest.raises(ValueError, match="duplicate"):
        reconcile_stock_daily_sources({"baostock":[dict(row),dict(row)]})
    with pytest.raises(ValueError, match="does not match"):
        reconcile_stock_daily_sources({"baostock":[dict(row, source="akshare")]})


def test_daily_bars_source_reconciliation_rejects_non_finite_values():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    row = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10,"high":11,"low":9,"close":10.5,"volume":100,"turnover":float("nan"),
    }
    with pytest.raises(ValueError, match="finite"):
        reconcile_stock_daily_sources({"baostock":[row]})


def test_daily_bars_reconciliation_cli_reads_parquet_and_writes_json(tmp_path, monkeypatch):
    import json
    import sys
    import pyarrow as pa
    import pyarrow.parquet as pq
    import importlib.util
    script_path = __import__("pathlib").Path(__file__).resolve().parents[2] / "scripts/reconcile_daily_bars.py"
    spec = importlib.util.spec_from_file_location("reconcile_daily_bars_script", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    main = module.main

    row = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10.0,"high":11.0,"low":9.0,"close":10.5,
        "volume":1200,"turnover":12345.0,"source":"baostock",
    }
    source_path = tmp_path / "baostock.parquet"
    pq.write_table(pa.Table.from_pylist([row]), source_path)
    output = tmp_path / "report" / "reconciliation.json"
    monkeypatch.setattr(sys, "argv", [
        "reconcile_daily_bars.py",
        "--input", f"baostock={source_path}",
        "--output", str(output),
    ])
    main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["counts"] == {"matched":0,"mismatch":0,"coverage_gap":0,"single_source":1}
    assert report["rows"][0]["comparison_status"] == "single_source"


def test_daily_bars_reconciliation_cli_exits_nonzero_on_conflicts(tmp_path, monkeypatch):
    import sys
    import pyarrow as pa
    import pyarrow.parquet as pq
    import importlib.util
    script_path = __import__("pathlib").Path(__file__).resolve().parents[2] / "scripts/reconcile_daily_bars.py"
    spec = importlib.util.spec_from_file_location("reconcile_daily_bars_conflict_script", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    main = module.main

    base = {
        "security_code":"600000.SH", "trade_date":date(2026,12,14),
        "open":10.0,"high":11.0,"low":9.0,"close":10.5,
        "volume":1200,"turnover":12345.0,
    }
    first, second = tmp_path / "a.parquet", tmp_path / "b.parquet"
    pq.write_table(pa.Table.from_pylist([dict(base, source="baostock")]), first)
    pq.write_table(pa.Table.from_pylist([dict(base, source="akshare", volume=1201)]), second)
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "reconcile_daily_bars.py",
        "--input", f"baostock={first}",
        "--input", f"akshare={second}",
        "--output", str(output),
    ])
    with pytest.raises(SystemExit, match="found conflicts"):
        main()
    assert output.exists()



def test_daily_bars_reconciliation_rejects_non_date_and_datetime_keys():
    from datetime import date, datetime
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    base = {
        "security_code": "600000.SH",
        "open": 10, "high": 11, "low": 9, "close": 10.5,
        "volume": 100, "turnover": 1000,
    }
    for invalid_day in ("2026-12-14", datetime(2026, 12, 14)):
        with pytest.raises(ValueError, match="date trade_date"):
            reconcile_stock_daily_sources({
                "baostock": [dict(base, trade_date=invalid_day)]
            })


def test_daily_bars_reconciliation_rejects_noncanonical_security_codes():
    from datetime import date
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    row = {
        "security_code": "600000.sh", "trade_date": date(2026, 12, 14),
        "open": 10, "high": 11, "low": 9, "close": 10.5,
        "volume": 100, "turnover": 1000,
    }
    with pytest.raises(ValueError, match="canonical security"):
        reconcile_stock_daily_sources({"baostock": [row]})



def test_daily_bars_reconciliation_publishes_derived_manifest_and_lineage(tmp_path):
    import importlib.util
    from datetime import datetime, timezone
    from pathlib import Path
    from ashare_data.metadata import MetadataCatalog, build_manifest, file_record, write_manifest
    from ashare_data.metadata.source_registry import load_source_registry

    root = Path(__file__).resolve().parents[2]
    script_path = root / "scripts/reconcile_daily_bars.py"
    spec = importlib.util.spec_from_file_location("reconcile_daily_bars_publish", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    data_root = tmp_path / "data"
    data_root.mkdir()
    input_file = data_root / "normalized.parquet"
    input_file.write_bytes(b"normalized-fixture")
    parent = build_manifest(
        dataset_name="stock_daily", dataset_version="1.0.0", layer="NORMALIZED",
        source_id="baostock", collected_at=datetime(2026,12,14,tzinfo=timezone.utc),
        run_id="parent-run", schema_registry_version="1.4.0", code_version="test",
        files=[file_record(input_file, root=data_root)], row_count=1,
        min_date=date(2026,12,14), max_date=date(2026,12,14), quality_status="passed",
    )
    manifest_root = tmp_path / "manifests"
    parent_path = write_manifest(parent, manifest_root)
    catalog_path = tmp_path / "catalog.duckdb"
    with MetadataCatalog(catalog_path) as catalog:
        registry = load_source_registry(root / "configs/sources/registry.yaml")
        catalog.register_source_registry(registry)
        catalog.register_manifest(parent, manifest_path=parent_path)

    output = data_root / "derived/report.json"
    output.parent.mkdir(parents=True)
    output.write_text('{"row_count":1,"counts":{"matched":1},"rows":[{}]}', encoding="utf-8")
    derived_id = module._publish_derived_report(
        output=output, data_root=data_root, manifest_root=manifest_root,
        catalog_path=catalog_path, parent_manifest_ids=[parent.manifest_id],
        run_id="reconcile-run", code_version="test",
    )
    with MetadataCatalog(catalog_path) as catalog:
        rows = catalog.list_manifests("daily_bars_reconciliation")
        assert rows[0]["manifest_id"] == derived_id
        assert rows[0]["quality_status"] == "passed"
        assert rows[0]["row_count"] == 1
        from ashare_data.schema.registry import load_registry
        registry = load_registry(root / "configs/schemas/registry.yaml")
        assert rows[0]["schema_registry_version"] == registry["schema_registry_version"]
        assert catalog.lineage(derived_id) == [parent.manifest_id]



def test_three_provider_daily_bars_normalize_to_the_same_canonical_observation():
    from datetime import timezone
    from ashare_data.market_data import normalize_stock_daily
    from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources

    collected_at = datetime(2026, 12, 18, tzinfo=timezone.utc)
    start = end = date(2026, 12, 14)
    expected = {
        "security_code": "600000.SH",
        "trade_date": date(2026, 12, 14),
        "open": 10.0,
        "high": 11.0,
        "low": 9.0,
        "close": 10.5,
        "volume": 1200,
        "turnover": 12345.0,
    }
    provider_fixtures = {
        "baostock": {
            "raw": {"date": "2026-12-14", "open": "10", "high": "11",
                    "low": "9", "close": "10.5", "volume": "1200", "amount": "12345"},
            "columns": {"trade_date": "date", "open": "open", "high": "high",
                        "low": "low", "close": "close", "volume": "volume", "turnover": "amount"},
            "volume_unit": "share",
            "turnover_unit": "CNY",
        },
        "akshare": {
            "raw": {"日期": "2026-12-14", "开盘": "10", "最高": "11",
                    "最低": "9", "收盘": "10.5", "成交量": "12", "成交额": "12345"},
            "columns": {"trade_date": "日期", "open": "开盘", "high": "最高",
                        "low": "最低", "close": "收盘", "volume": "成交量", "turnover": "成交额"},
            "volume_unit": "lot",
            "turnover_unit": "CNY",
        },
        "tqcenter": {
            "raw": {"trade_date": "2026-12-14", "o": "10", "h": "11",
                    "l": "9", "c": "10.5", "v": "12", "a": "1.2345"},
            "columns": {"trade_date": "trade_date", "open": "o", "high": "h",
                        "low": "l", "close": "c", "volume": "v", "turnover": "a"},
            "volume_unit": "lot",
            "turnover_unit": "10k_CNY",
        },
    }
    normalized = {}
    for source, fixture in provider_fixtures.items():
        # AKShare and TQCenter report lots; BaoStock reports shares.
        # TQCenter additionally reports turnover in 10k CNY.
        volume_unit = fixture["volume_unit"]
        raw = dict(fixture["raw"])
        rows = normalize_stock_daily(
            [raw], security="600000.SH", source=source,
            collected_at=collected_at, start_date=start, end_date=end,
            columns=fixture["columns"], volume_unit=volume_unit,
            turnover_unit=fixture["turnover_unit"], adjustment="none",
        )
        normalized[source] = rows
        for field, value in expected.items():
            assert rows[0][field] == value, f"{source} normalized {field}"

    report = reconcile_stock_daily_sources(normalized)
    assert len(report) == 1
    assert report[0]["comparison_status"] == "matched"
    assert report[0]["source_ids"] == ["akshare", "baostock", "tqcenter"]

    # A provider disagreement must survive normalization and be reported,
    # rather than being silently hidden by a source-precedence rule.
    normalized["akshare"][0]["close"] = 10.51
    conflict = reconcile_stock_daily_sources(normalized)
    assert conflict[0]["comparison_status"] == "mismatch"
    assert conflict[0]["field_differences"] == [{
        "field": "close",
        "values": {"akshare": "10.51", "baostock": "10.5", "tqcenter": "10.5"},
    }]



def test_three_source_daily_bars_raw_to_parquet_and_derived_lineage_e2e(tmp_path, monkeypatch, capsys):
    import importlib.util
    import json
    from pathlib import Path
    import pyarrow.parquet as pq
    from ashare_data.collection.daily_bars import (
        RawDailyBarsCollector,
    )
    from ashare_data.metadata import MetadataCatalog

    root = Path(__file__).resolve().parents[2]
    collector_script = root / "scripts/collect_daily_bars.py"
    spec = importlib.util.spec_from_file_location("collect_daily_bars_e2e", collector_script)
    collector_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(collector_module)
    monkeypatch.setattr(collector_module, "ROOT", root)

    provider_fixtures = {
        "baostock": {
            "date_column": "date",
            "columns": {"trade_date": "date", "open": "open", "high": "high",
                        "low": "low", "close": "close", "volume": "volume", "turnover": "amount"},
            "volume_unit": "share", "turnover_unit": "CNY",
            "row": {"date": "2026-12-14", "open": "10", "high": "11", "low": "9",
                    "close": "10.5", "volume": "1200", "amount": "12345"},
        },
        "akshare": {
            "date_column": "日期",
            "columns": {"trade_date": "日期", "open": "开盘", "high": "最高",
                        "low": "最低", "close": "收盘", "volume": "成交量", "turnover": "成交额"},
            "volume_unit": "lot", "turnover_unit": "CNY",
            "row": {"日期": "2026-12-14", "开盘": "10", "最高": "11", "最低": "9",
                    "收盘": "10.5", "成交量": "12", "成交额": "12345"},
        },
        "tqcenter": {
            "date_column": "交易日期",
            "columns": {"trade_date": "交易日期", "open": "开", "high": "高",
                        "low": "低", "close": "收", "volume": "量", "turnover": "额"},
            "volume_unit": "lot", "turnover_unit": "10k_CNY",
            "row": {"交易日期": "2026-12-14", "开": "10", "高": "11", "低": "9",
                    "收": "10.5", "量": "12", "额": "1.2345"},
        },
    }

    def source_config(args):
        fixture = provider_fixtures[args.source]
        raw_collector = RawDailyBarsCollector(
            args.source,
            lambda *_: [dict(fixture["row"], provider_marker=args.source)],
            date_column=fixture["date_column"],
        )
        return (
            raw_collector, fixture["columns"],
            fixture["volume_unit"], fixture["turnover_unit"],
        )

    monkeypatch.setattr(collector_module, "_source_config", source_config)
    data_root = tmp_path / "data"
    manifest_root = tmp_path / "manifests"
    catalog_path = tmp_path / "catalog.duckdb"
    normalized_manifests = {}
    normalized_paths = {}

    for source in ("baostock", "akshare", "tqcenter"):
        monkeypatch.setattr(sys, "argv", [
            "collect_daily_bars.py", "--source", source,
            "--security-codes", "600000.SH",
            "--start-date", "2026-12-14", "--end-date", "2026-12-14",
            "--data-root", str(data_root), "--manifest-root", str(manifest_root),
            "--catalog-path", str(catalog_path), "--run-id", f"daily-e2e-{source}",
        ])
        collector_module.main()
        result = json.loads(capsys.readouterr().out)
        assert result["quality_passed"] is True
        assert result["quality_failed_batch_count"] == 0
        assert result["failed_security_count"] == 0
        assert result["raw_row_count"] == result["normalized_row_count"] == 1
        normalized_manifests[source] = result["normalized_manifest_id"]
        assert result["normalized_manifest_ids"] == [result["normalized_manifest_id"]]
        normalized_paths[source] = Path(result["normalized_data_path"])
        assert normalized_paths[source].is_file()
        parquet_rows = pq.read_table(normalized_paths[source]).to_pylist()
        assert parquet_rows[0]["volume"] == 1200
        assert parquet_rows[0]["turnover"] == 12345

    with MetadataCatalog(catalog_path) as catalog:
        for source, manifest_id in normalized_manifests.items():
            lineage = catalog.lineage(manifest_id)
            assert len(lineage) == 1
            raw_rows = catalog.list_manifests("raw_stock_daily")
            assert any(item["manifest_id"] == lineage[0] for item in raw_rows)

    reconciliation_script = root / "scripts/reconcile_daily_bars.py"
    reconcile_spec = importlib.util.spec_from_file_location(
        "reconcile_daily_bars_e2e", reconciliation_script,
    )
    reconcile_module = importlib.util.module_from_spec(reconcile_spec)
    reconcile_spec.loader.exec_module(reconcile_module)
    report_path = data_root / "derived/daily-bars-reconciliation.json"
    argv = ["reconcile_daily_bars.py"]
    for source in ("baostock", "akshare", "tqcenter"):
        argv.extend(["--input", f"{source}={normalized_paths[source]}"])
    for manifest_id in normalized_manifests.values():
        argv.extend(["--parent-manifest", manifest_id])
    argv.extend([
        "--output", str(report_path), "--data-root", str(data_root),
        "--manifest-root", str(manifest_root), "--catalog-path", str(catalog_path),
        "--run-id", "daily-e2e-reconciliation", "--code-version", "test",
    ])
    monkeypatch.setattr(sys, "argv", argv)
    reconcile_module.main()
    cli_result = json.loads(capsys.readouterr().out)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert cli_result["counts"] == {"matched": 1, "mismatch": 0, "coverage_gap": 0, "single_source": 0}
    assert report["rows"][0]["comparison_status"] == "matched"

    with MetadataCatalog(catalog_path) as catalog:
        derived = catalog.list_manifests("daily_bars_reconciliation")
        assert derived[0]["manifest_id"] == cli_result["derived_manifest_id"]
        assert set(catalog.lineage(cli_result["derived_manifest_id"])) == set(
            normalized_manifests.values()
        )

    # The adjustment-factor pipeline must consume the same unadjusted daily
    # bars, and must reject ambiguous source closes rather than picking one.
    from datetime import timezone
    from ashare_data.corporate_actions_mapping import (
        publish_corporate_action_adjustment_factors,
        publish_reconciled_corporate_action_batch,
    )
    with MetadataCatalog(catalog_path) as catalog:
        from ashare_data.metadata.source_registry import load_source_registry
        catalog.register_source_registry(load_source_registry(root / "configs/sources/registry.yaml"))
        corporate = publish_reconciled_corporate_action_batch(
            {"akshare": [{
                "security_code": "600000.SH",
                "source_endpoint": "stock_dividend_cninfo",
                "source_payload": {
                    "实施方案公告日期": "2026-12-01",
                    "除权日": "2026-12-15",
                    "派息比例": 2.5,
                },
            }]},
            collected_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
            run_id="daily-e2e-corporate-action",
            data_root=str(data_root), manifest_root=str(manifest_root),
            catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        factors = publish_corporate_action_adjustment_factors(
            None, collected_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
            run_id="daily-e2e-adjustment-factors",
            data_root=str(data_root), manifest_root=str(manifest_root),
            catalog=catalog,
            schema_registry_path=str(root / "configs/schemas/registry.yaml"),
            quality_rules_path=str(root / "configs/quality/rules.yaml"),
            code_version="test",
        )
        assert factors["status"] == "adjustment_factors_published"
        assert factors["parent_manifest_id"] == corporate["normalized_manifest"].manifest_id
        factor_files = [
            item for item in catalog.list_files(factors["manifest"].manifest_id)
            if item["file_path"].endswith(".parquet")
        ]
        factor_rows = pq.read_table(data_root / factor_files[0]["file_path"]).to_pylist()
        assert factor_rows[0]["previous_close"] == 10.5000000000
        assert factor_rows[0]["theoretical_ex_price"] == 10.2500000000
        factor_lineage = set(catalog.lineage(factors["manifest"].manifest_id))
        assert corporate["normalized_manifest"].manifest_id in factor_lineage
        assert set(normalized_manifests.values()).issubset(factor_lineage)


def test_akshare_daily_smoke_reports_rate_limit_without_retry(tmp_path, monkeypatch, capsys):
    import importlib.util
    import json
    from pathlib import Path
    from types import SimpleNamespace

    root = Path(__file__).resolve().parents[2]
    script_path = root / "scripts/smoke_daily_bars.py"
    spec = importlib.util.spec_from_file_location("smoke_daily_bars_rate_limit", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    calls = []
    def limited_collector():
        def collect(request):
            calls.append(request)
            raise RuntimeError("Push2RateLimitError: temporary provider rate limit")
        return SimpleNamespace(collect=collect)

    monkeypatch.setattr(module, "akshare_collector", limited_collector)
    monkeypatch.setattr(sys, "argv", [
        "smoke_daily_bars.py", "--source", "akshare",
        "--security-code", "600000.SH",
        "--start-date", "2026-12-10", "--end-date", "2026-12-18",
    ])
    module.main()
    result = json.loads(capsys.readouterr().out)
    assert len(calls) == 1
    assert result["status"] == "deferred_rate_limited"
    assert result["live_validation"] == "not_completed"


def test_tqcenter_native_stock_collector_reuses_native_market_data_adapter(monkeypatch):
    import pandas as pd
    from ashare_data.collection import tqcenter_client
    from ashare_data.collection.daily_bars import (
        fetch_tqcenter_daily_bars, tqcenter_native_collector,
    )

    calls = []
    class FakeTQ:
        def get_market_data(self, **kwargs):
            calls.append(kwargs)
            return {
                field: pd.DataFrame(
                    {"600000.SH": [value]}, index=["20261214"],
                )
                for field, value in {
                    "Open": 10, "High": 11, "Low": 9,
                    "Close": 10.5, "Volume": 12, "Amount": 1.2345,
                }.items()
            }

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    start = date(2026, 12, 14)
    end = date(2026, 12, 14)
    direct = fetch_tqcenter_daily_bars(
        "600000.SH", start, end, initialize_path="C:/tdx/client.py",
    )
    assert direct[0]["close"] == 10.5

    collector = tqcenter_native_collector(
        volume_unit="lot", turnover_unit="10k_CNY",
        initialize_path="C:/tdx/client.py",
    )
    rows = collector.collect(request("tqcenter", start=start, end=end))
    assert rows[0]["volume"] == 1200
    assert rows[0]["turnover"] == 12345
    assert rows[0]["close"] == 10.5
    assert len(calls) == 2
    for call in calls:
        assert call["stock_list"] == ["600000.SH"]
        assert call["start_time"] == "20261214"
        assert call["end_time"] == "20261214"
        assert call["period"] == "1d"
        assert call["dividend_type"] == "none"
        assert call["fill_data"] is False
