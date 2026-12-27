from datetime import date
import json
from pathlib import Path
import subprocess
import sys

import pyarrow.parquet as pq
import yaml

from ashare_data.collection.index_daily import RawIndexDailyCollector
from ashare_data.collection.protocol import CollectionRequest


def test_raw_index_collector_preserves_provider_fields_and_canonical_scope():
    collector = RawIndexDailyCollector(
        "tqcenter", lambda code, *_: [{"d":"2026-12-14","open":3900,"close":3910}],
        date_column="d",
    )
    request = CollectionRequest(
        "tqcenter", "index_daily", "raw-index-test",
        start_date=date(2026,12,10), end_date=date(2026,12,18),
        security_codes=("000001.SH",),
    )
    rows = list(collector.collect(request))
    assert rows == [{
        "d":"2026-12-14","open":3900,"close":3910,
        "index_code":"000001.SH","trade_date":"2026-12-14",
    }]


def test_raw_index_collector_rejects_wrong_baostock_index():
    collector = RawIndexDailyCollector(
        "baostock", lambda *_: [{"date":"2026-12-14","code":"sz.399001"}],
        date_column="date", identity_column="code",
    )
    request = CollectionRequest(
        "baostock", "index_daily", "wrong-index-test",
        start_date=date(2026,12,10), end_date=date(2026,12,18),
        security_codes=("000001.SH",),
    )
    import pytest
    with pytest.raises(ValueError, match="different index"):
        list(collector.collect(request))


def test_index_registry_contains_curated_cn_benchmarks():
    path = Path(__file__).resolve().parents[2] / "configs/indexes/cn_important.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    codes = {item["index_code"] for item in data["indexes"]}
    assert data["market"] == "CN"
    assert {"000001.SH","399001.SZ","000300.SH","000905.SH","000852.SH","399006.SZ","000016.SH","000688.SH"} <= codes
    assert all(item["provider_symbols"]["baostock"] for item in data["indexes"])


def test_collect_index_daily_cli_publishes_raw_normalized_manifest_and_catalog(tmp_path):
    root = Path(__file__).resolve().parents[2]
    module = tmp_path / "fake_index_source.py"
    module.write_text(
        "def fetch(code, start, end):\n"
        "    return [{'d':'2026-12-14','o':3900,'h':3920,'l':3890,'c':3910,'v':100,'a':123456}]\n",
        encoding="utf-8",
    )
    output = subprocess.run([
        sys.executable, str(root / "scripts/collect_index_daily.py"),
        "--source","tqcenter","--index-codes","000001.SH,399001.SZ",
        "--start-date","2026-12-10","--end-date","2026-12-18",
        "--run-id","index-pipeline-e2e","--data-root",str(tmp_path/"data"),
        "--manifest-root",str(tmp_path/"manifests"),"--catalog-path",str(tmp_path/"catalog.duckdb"),
        "--tqcenter-callable","fake_index_source:fetch",
        "--tqcenter-columns",'{"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"}',
        "--tqcenter-volume-unit","share","--tqcenter-turnover-unit","CNY",
    ], cwd=root, env={**__import__("os").environ,"PYTHONPATH":__import__("os").pathsep.join((str(root / "src"), str(tmp_path)))}, capture_output=True, text=True)
    assert output.returncode == 0, output.stdout + output.stderr
    result = json.loads(output.stdout)
    assert result["quality_passed"] is True
    assert result["raw_row_count"] == 2
    assert result["normalized_row_count"] == 2
    parquet_path = Path(result["normalized_manifest_path"]).parents[2] / "data" / "normalized" / "market" / "index_daily" / "tqcenter" / "index-pipeline-e2e.parquet"
    assert parquet_path.exists()
    rows = pq.read_table(parquet_path).to_pylist()
    assert {row["index_code"] for row in rows} == {"000001.SH","399001.SZ"}
    assert result["reused"] is False
    normalized_manifest = json.loads(Path(result["normalized_manifest_path"]).read_text(encoding="utf-8"))
    assert normalized_manifest["parameters"]["provider_api"] == "fake_index_source:fetch"
    assert normalized_manifest["parameters"]["volume_unit"] == "share"
    assert normalized_manifest["parameters"]["turnover_unit"] == "CNY"
    repeated = subprocess.run([
        sys.executable, str(root / "scripts/collect_index_daily.py"),
        "--source","tqcenter","--index-codes","000001.SH,399001.SZ",
        "--start-date","2026-12-10","--end-date","2026-12-18",
        "--run-id","index-pipeline-e2e","--data-root",str(tmp_path/"data"),
        "--manifest-root",str(tmp_path/"manifests"),"--catalog-path",str(tmp_path/"catalog.duckdb"),
        "--tqcenter-callable","fake_index_source:fetch",
        "--tqcenter-columns",'{\"trade_date\":\"d\",\"open\":\"o\",\"high\":\"h\",\"low\":\"l\",\"close\":\"c\",\"volume\":\"v\",\"turnover\":\"a\"}',
        "--tqcenter-volume-unit","share","--tqcenter-turnover-unit","CNY",
    ], cwd=root, env={**__import__("os").environ,"PYTHONPATH":__import__("os").pathsep.join((str(root / "src"), str(tmp_path)))}, capture_output=True, text=True)
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert json.loads(repeated.stdout)["reused"] is True


def test_index_registry_selects_p0_by_default_and_all_priorities():
    from scripts.collect_index_daily import _load_index_registry, _select_index_entries
    root = Path(__file__).resolve().parents[2]
    registry = _load_index_registry(root / "configs/indexes/cn_important.yaml")
    p0 = _select_index_entries(registry, "P0")
    all_entries = _select_index_entries(registry, "ALL")
    assert len(p0) == 6
    assert len(all_entries) == 8
    assert all(item["priority"] == "P0" for item in p0)


def test_tqcenter_index_pipeline_requires_explicit_volume_and_turnover_units():
    import pytest
    from types import SimpleNamespace
    from scripts.collect_index_daily import _source_config
    args = SimpleNamespace(
        source="tqcenter", tqcenter_callable="fake:fetch",
        tqcenter_columns='{"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"}',
        tqcenter_volume_unit=None, tqcenter_turnover_unit=None,
    )
    with pytest.raises(ValueError, match="explicit"):
        _source_config(args)


def test_tqcenter_native_source_is_default_when_no_custom_callable():
    from types import SimpleNamespace
    from scripts.collect_index_daily import _source_config

    args = SimpleNamespace(
        source="tqcenter", tqcenter_callable=None, tqcenter_columns=None,
        tqcenter_volume_unit="share", tqcenter_turnover_unit="10k_CNY",
        tqcenter_initialize_path="C:/Tdx/collect_index_daily.py",
    )
    raw, columns, volume_unit, turnover_unit, api = _source_config(args)
    assert raw.source_id == "tqcenter"
    assert columns["trade_date"] == "trade_date"
    assert volume_unit == "share"
    assert turnover_unit == "10k_CNY"
    assert api == "tq.get_market_data"



def test_preferred_index_daily_uses_tqcenter_priority_and_tracks_conflicts():
    import json
    from ashare_data.index_data_reconciliation import select_preferred_index_daily

    key = {"index_code": "000001.SH", "trade_date": date(2026, 1, 5)}
    rows = select_preferred_index_daily({
        "tqcenter": [{**key, "open": 3000, "high": 3100, "low": 2990,
                      "close": None, "volume": 100, "turnover": None,
                      "source": "tqcenter"}],
        "akshare": [{**key, "open": 3001, "high": 3101, "low": 2991,
                     "close": 3050, "volume": 110, "turnover": 5000,
                     "source": "akshare"}],
    })
    assert rows[0]["open"] == 3000
    assert rows[0]["close"] == 3050
    assert rows[0]["reconciliation_status"] == "conflict"
    assert json.loads(rows[0]["field_sources_json"])["close"] == "akshare"


def test_preferred_index_daily_rejects_duplicate_source_rows():
    import pytest
    from ashare_data.index_data_reconciliation import select_preferred_index_daily

    row = {"index_code": "000001.SH", "trade_date": date(2026, 1, 5), "close": 3000}
    with pytest.raises(ValueError, match="duplicate"):
        select_preferred_index_daily({"tqcenter": [row, row]})



def test_preferred_index_daily_schema_and_quality_contract():
    from ashare_data.index_data_reconciliation import select_preferred_index_daily
    from ashare_data.dataset_pipeline import build_dataset_table
    from ashare_data.quality.validator import QualityValidator

    root = Path(__file__).resolve().parents[2]
    rows = select_preferred_index_daily({
        "tqcenter": [{
            "index_code": "000001.SH", "trade_date": date(2026, 1, 5),
            "open": 3000, "high": 3100, "low": 2990, "close": 3050,
            "volume": 100, "turnover": 5000, "source": "tqcenter",
        }]
    })
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report = build_dataset_table(
        rows, dataset_name="index_daily_preferred",
        registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id="preferred-index-quality-test",
    )
    assert table.num_rows == 1
    assert report.passed is True



def test_index_daily_coverage_audit_reports_missing_index_days():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    rows={"preferred":[
        {"index_code":"000300.SH","trade_date":date(2026,1,2)},
    ]}
    report=audit_index_daily_coverage(
        rows,expected_trade_dates=[date(2026,1,2),date(2026,1,5)],
        index_ranges={"000300.SH":(date(2026,1,1),None)},
        calendar_baseline_complete=True,
    )
    assert report["status"]=="coverage_gap"
    assert report["sources"]["preferred"]["missing_rows"]==1


def test_index_daily_coverage_requires_complete_calendar_baseline():
    from ashare_data.index_data_reconciliation import audit_index_daily_coverage

    report=audit_index_daily_coverage(
        {"preferred":[
            {"index_code":"000300.SH","trade_date":date(2026,1,2)},
        ]},expected_trade_dates=[date(2026,1,2)],
        index_ranges={"000300.SH":(date(2026,1,1),None)},
        calendar_baseline_complete=False,
    )
    assert report["status"]=="calendar_baseline_unverified"


def test_native_tqcenter_index_units_are_lots():
    from types import SimpleNamespace
    from scripts.collect_index_daily import _source_config
    args = SimpleNamespace(source="tqcenter", tqcenter_callable=None,
                           tqcenter_initialize_path=None, tqcenter_volume_unit=None,
                           tqcenter_turnover_unit=None)
    _, _, volume, turnover, api = _source_config(args)
    assert (volume, turnover, api) == ("lot", "10k_CNY", "tq.get_market_data")
    args.tqcenter_volume_unit = "share"
    assert _source_config(args)[2] == "share"
