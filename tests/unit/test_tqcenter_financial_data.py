from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.financial_data import (
    TQCenterFinancialDataCollector,
    fetch_tqcenter_financial_data,
)


def test_tqcenter_financial_data_preserves_announcement_and_report_period():
    calls = []
    def fetch(**kwargs):
        calls.append(kwargs)
        return {
            "600000.SH": pd.DataFrame([{
                "FN1": 1.25, "FN96": 100000000.0,
                "announce_time": 20250403, "tag_time": 20241231,
            }]),
        }

    rows = fetch_tqcenter_financial_data(
        fetch, ["600000.SH"], ["FN1", "fn96"],
        date(2025, 1, 1), date(2025, 12, 31),
        report_type="announce_time",
    )
    assert calls == [{
        "stock_list": ["600000.SH"],
        "field_list": ["FN1", "FN96"],
        "start_time": "20250101",
        "end_time": "20251231",
        "report_type": "announce_time",
    }]
    assert rows[0]["announcement_date"] == "2025-04-03"
    assert rows[0]["report_period"] == "2024-12-31"
    assert rows[0]["source_payload"]["FN1"] == 1.25
    assert rows[0]["source_payload"]["FN96"] == 100000000.0


def test_tqcenter_financial_data_can_filter_by_report_period():
    rows = fetch_tqcenter_financial_data(
        lambda **_: {
            "600000.SH": [{
                "FN1": 1.25, "announce_time": 20250403, "tag_time": 20241231,
            }],
        },
        ["600000.SH"], ["FN1"],
        date(2024, 1, 1), date(2024, 12, 31),
        report_type="tag_time",
    )
    assert rows[0]["report_type"] == "tag_time"


def test_tqcenter_financial_data_rejects_missing_codes_invalid_fields_and_duplicate_rows():
    with pytest.raises(ValueError, match="omitted requested"):
        fetch_tqcenter_financial_data(
            lambda **_: {}, ["600000.SH"], ["FN1"], date(2025, 1, 1),
        )
    with pytest.raises(ValueError, match="FN metric"):
        fetch_tqcenter_financial_data(
            lambda **_: {}, ["600000.SH"], ["close"], date(2025, 1, 1),
        )
    with pytest.raises(ValueError, match="duplicate financial revision"):
        fetch_tqcenter_financial_data(
            lambda **_: {
                "600000.SH": [
                    {"FN1": 1, "announce_time": 20250403, "tag_time": 20241231},
                    {"FN1": 2, "announce_time": 20250403, "tag_time": 20241231},
                ],
            },
            ["600000.SH"], ["FN1"], date(2025, 1, 1),
        )


def test_tqcenter_financial_data_enforces_row_limit_and_explicit_report_type():
    with pytest.raises(ValueError, match="more than 1"):
        fetch_tqcenter_financial_data(
            lambda **_: {
                "600000.SH": [
                    {"FN1": 1, "announce_time": 20250403, "tag_time": 20241231},
                    {"FN1": 2, "announce_time": 20251030, "tag_time": 20250930},
                ],
            },
            ["600000.SH"], ["FN1"], date(2025, 1, 1),
            max_rows_per_security=1,
        )
    with pytest.raises(ValueError, match="report_type"):
        fetch_tqcenter_financial_data(
            lambda **_: {}, ["600000.SH"], ["FN1"], date(2025, 1, 1),
            report_type="latest",
        )


def test_tqcenter_financial_collector_uses_shared_native_client(monkeypatch):
    from ashare_data.collection import tqcenter_client

    calls = []
    class FakeTQ:
        def get_financial_data(self, **kwargs):
            calls.append(kwargs)
            return {
                "600000.SH": [{
                    "FN1": 1.25, "announce_time": 20250403, "tag_time": 20241231,
                }],
            }

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    collector = TQCenterFinancialDataCollector(initialize_path="C:/tdx/financial.py")
    request = CollectionRequest(
        "tqcenter", "financial_statements_raw", "tq-financial-smoke",
        start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
        security_codes=("600000.SH",),
        parameters={"field_list": ["FN1"], "report_type": "announce_time"},
    )
    rows = list(collector.collect(request))
    assert rows[0]["report_period"] == "2024-12-31"
    assert calls[0]["field_list"] == ["FN1"]


def test_manual_tqcenter_financial_smoke_is_bounded_and_marks_pit_limits(monkeypatch, capsys):
    import importlib.util
    import json
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts/smoke_tqcenter_financial_data.py"
    spec = importlib.util.spec_from_file_location("smoke_tqcenter_financial_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeCollector:
        def __init__(self, **kwargs):
            pass
        def collect(self, request):
            assert request.parameters["field_list"] == ["FN1", "FN96"]
            assert request.parameters["report_type"] == "announce_time"
            return [{
                "security_code": "600000.SH",
                "report_period": "2024-12-31",
                "announcement_date": "2025-04-03",
                "source_payload": {"FN1": 1.25},
            }]

    monkeypatch.setattr(module, "TQCenterFinancialDataCollector", FakeCollector)
    monkeypatch.setattr(sys, "argv", [
        "smoke_tqcenter_financial_data.py",
        "--security-code", "600000.SH",
        "--fields", "FN1,FN96",
        "--start-date", "2025-01-01",
        "--end-date", "2025-12-31",
    ])
    module.main()
    result = json.loads(capsys.readouterr().out)
    assert result["row_count"] == 1
    assert "available_at remains date-granular" in result["pit_note"]
    assert "not converted to NULL" in result["null_semantics"]


def test_tqcenter_financial_data_rejects_omitted_requested_metric():
    with pytest.raises(ValueError, match="omitted requested fields"):
        fetch_tqcenter_financial_data(
            lambda **_: {
                "600000.SH": [{
                    "FN1": 1.25, "announce_time": 20250403, "tag_time": 20241231,
                }],
            },
            ["600000.SH"], ["FN1", "FN96"], date(2025, 1, 1),
        )



def test_tqcenter_financial_mapping_preserves_zero_and_uses_conservative_pit_time():
    from datetime import datetime, timezone
    from decimal import Decimal
    from ashare_data.financial_mapping import map_tqcenter_financial_rows

    raw = [{
        "security_code": "600000.SH",
        "report_period": "2024-12-31",
        "announcement_date": "2025-04-03",
        "source_payload": {"FN1": 0, "FN96": 100000000},
        "requested_fields": ["FN1", "FN96"],
    }]
    field_map = {
        "field_map_version": "fixture-v1",
        "fields": {
            "FN1": {"metric_code": "basic_eps", "statement_type": "income",
                    "unit": "CNY/share", "currency": "CNY"},
            "FN96": {"metric_code": "cash_total", "statement_type": "balance",
                     "unit": "CNY", "currency": "CNY"},
        },
    }
    rows = map_tqcenter_financial_rows(
        raw, field_map=field_map,
        collected_at=datetime(2025, 4, 4, tzinfo=timezone.utc),
    )
    assert len(rows) == 2
    eps = next(row for row in rows if row["metric_code"] == "basic_eps")
    assert eps["metric_value"] == Decimal("0")
    assert eps["available_at"] == datetime(2025, 4, 3, 15, 59, 59, tzinfo=timezone.utc)
    assert eps["source_record_id"]
    assert eps["revision_id"]


def test_tqcenter_financial_mapping_rejects_unknown_fn_codes_and_bad_map():
    from datetime import datetime, timezone
    from ashare_data.financial_mapping import map_tqcenter_financial_rows

    raw = [{
        "security_code": "600000.SH", "report_period": "2024-12-31",
        "announcement_date": "2025-04-03", "source_payload": {"FN999": 1},
        "requested_fields": ["FN999"],
    }]
    with pytest.raises(ValueError, match="field_map"):
        map_tqcenter_financial_rows(
            raw, field_map={"field_map_version":"v1","fields":{}},
            collected_at=datetime(2025, 4, 4, tzinfo=timezone.utc),
        )



def test_tqcenter_financial_facts_cli_publishes_raw_and_pit_normalized_data(tmp_path):
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    import pyarrow.parquet as pq

    root = Path(__file__).resolve().parents[2]
    module = tmp_path / "fake_financial_source.py"
    module.write_text(
        "def fetch(**kwargs):\n"
        "    return {'600000.SH': [{'FN1': 0, 'FN96': 123456, "
        "'announce_time': 20250403, 'tag_time': 20241231}]}\n",
        encoding="utf-8",
    )
    field_map = tmp_path / "field-map.yaml"
    field_map.write_text(
        "field_map_version: fixture-v1\n"
        "fields:\n"
        "  FN1: {metric_code: basic_eps, statement_type: income, unit: CNY/share, currency: CNY}\n"
        "  FN96: {metric_code: cash_total, statement_type: balance, unit: CNY, currency: CNY}\n",
        encoding="utf-8",
    )
    result = subprocess.run([
        sys.executable, str(root / "scripts/collect_tqcenter_financial_facts.py"),
        "--security-codes", "600000.SH", "--fields", "FN1,FN96",
        "--field-map", str(field_map), "--start-date", "2025-01-01",
        "--end-date", "2025-12-31", "--run-id", "financial-facts-cli-test",
        "--tqcenter-callable", "fake_financial_source:fetch",
        "--data-root", str(tmp_path / "data"), "--raw-root", str(tmp_path / "raw"),
        "--manifest-root", str(tmp_path / "manifests"),
        "--catalog-path", str(tmp_path / "catalog.duckdb"),
    ], cwd=root, env={
        **os.environ,
        "PYTHONPATH": os.pathsep.join((str(root / "src"), str(tmp_path))),
    }, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "completed"
    assert payload["fact_count"] == 2
    assert payload["quality_passed"] is True
    files = list((tmp_path / "data" / "normalized" / "financial_facts" / "tqcenter").glob("*.parquet"))
    assert len(files) == 1
    rows = pq.read_table(files[0]).to_pylist()
    eps = next(row for row in rows if row["metric_code"] == "basic_eps")
    assert eps["metric_value"] == Decimal("0")
    assert eps["available_at"].isoformat() == "2025-04-03T15:59:59+00:00"



def test_tqcenter_financial_field_map_requires_explicit_currency():
    from ashare_data.financial_mapping import validate_financial_field_map

    with pytest.raises(ValueError, match="currency"):
        validate_financial_field_map({
            "field_map_version": "v1",
            "fields": {
                "FN1": {
                    "metric_code": "basic_eps",
                    "statement_type": "income",
                    "unit": "CNY/share",
                }
            },
        })



def test_baostock_financial_collector_and_mapper_keep_pubdate_pit():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from decimal import Decimal
    from ashare_data.collection.baostock_financial import fetch_baostock_financial_data
    from ashare_data.financial_mapping import map_baostock_financial_rows

    class Result:
        error_code = "0"
        error_msg = ""
        fields = ["code", "pubDate", "statDate", "netProfit", "epsTTM"]
        def __init__(self, has_row):
            self.rows = iter([
                ["sh.600000", "2025-04-03", "2024-12-31", "123456", "0.75"],
            ] if has_row else [])
        def next(self):
            try:
                self.current = next(self.rows)
                return True
            except StopIteration:
                return False
        def get_row_data(self):
            return self.current

    raw = fetch_baostock_financial_data(
        lambda **kwargs: Result(kwargs["quarter"] == 4), ["600000.SH"], ["netProfit", "epsTTM"],
        date(2024,1,1), date(2024,12,31), query_method="query_profit_data",
    )
    mapped = map_baostock_financial_rows(
        raw, field_map={
            "field_map_version":"baostock-fixture-v1",
            "fields":{
                "netProfit":{"metric_code":"net_profit","statement_type":"income","unit":"provider_native","currency":"CNY"},
                "epsTTM":{"metric_code":"eps_ttm","statement_type":"income","unit":"CNY/share","currency":"CNY"},
            },
        }, collected_at=datetime(2025,4,4,tzinfo=timezone.utc),
    )
    assert len(mapped)==2
    assert mapped[0]["source"]=="baostock"
    assert mapped[0]["available_at"]==datetime(2025,4,3,15,59,59,tzinfo=timezone.utc)
    assert mapped[0]["metric_value"] in {Decimal("123456"),Decimal("0.75")}


def test_baostock_financial_collector_rejects_unsupported_bse():
    from ashare_data.collection.baostock_financial import fetch_baostock_financial_data

    with pytest.raises(ValueError,match="does not support exchange"):
        fetch_baostock_financial_data(
            lambda **kwargs: None, ["430047.BJ"], ["netProfit"],
            date(2024,1,1), date(2024,12,31), query_method="query_profit_data",
        )



def test_akshare_financial_collector_and_mapper_keep_report_and_pub_dates():
    from datetime import datetime, timezone
    from decimal import Decimal
    from ashare_data.collection.akshare_financial import fetch_akshare_financial_data
    from ashare_data.financial_mapping import map_akshare_financial_rows

    raw = fetch_akshare_financial_data(
        lambda **kwargs: [{
            "报告日":"20241231","公告日期":"2025-03-31",
            "归母净利润":"123456","币种":"人民币","单位":"元",
        }],
        ["600000.SH"],["归母净利润"],
        date(2024,1,1),date(2024,12,31),statement="income",
    )
    mapped = map_akshare_financial_rows(
        raw,field_map={
            "field_map_version":"akshare-fixture-v1",
            "fields":{
                "归母净利润":{
                    "metric_code":"net_profit","statement_type":"income",
                    "unit":"CNY","currency":"CNY",
                },
            },
        },collected_at=datetime(2025,4,1,tzinfo=timezone.utc),
    )
    assert len(mapped)==1
    assert mapped[0]["source"]=="akshare"
    assert mapped[0]["report_period"]==date(2024,12,31)
    assert mapped[0]["available_at"]==datetime(2025,3,31,15,59,59,tzinfo=timezone.utc)
    assert mapped[0]["metric_value"]==Decimal("123456")



def test_financial_field_map_rejects_placeholder_templates():
    from ashare_data.financial_mapping import validate_financial_field_map

    with pytest.raises(ValueError, match="non-placeholder"):
        validate_financial_field_map({
            "field_map_version":"replace-with-reviewed-version",
            "fields":{
                "FN1":{
                    "metric_code":"replace_with_metric","statement_type":"income",
                    "unit":"replace_with_unit","currency":"replace_with_currency",
                },
            },
        })
