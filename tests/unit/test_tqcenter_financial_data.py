from datetime import date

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
