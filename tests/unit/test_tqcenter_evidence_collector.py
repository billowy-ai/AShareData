from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "tqcenter_evidence_collector.py"
SPEC = importlib.util.spec_from_file_location("tqcenter_evidence_collector", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_plan_accepts_explicit_bounded_call():
    calls = MODULE.validate_plan({
        "calls": [{
            "endpoint": "get_market_data",
            "parameters": {
                "stock_list": ["600000.SH"],
                "start_time": "20200101",
                "end_time": "20261218",
            },
        }],
    })
    assert len(calls) == 1


def test_plan_rejects_unallowlisted_endpoint():
    with pytest.raises(ValueError, match="not allowlisted"):
        MODULE.validate_plan({"calls": [{"endpoint": "arbitrary", "parameters": {}}]})


def test_plan_rejects_more_than_ten_securities():
    with pytest.raises(ValueError, match="1..10 explicit codes"):
        MODULE.validate_plan({
            "calls": [{
                "endpoint": "get_market_data",
                "parameters": {"stock_list": [f"{i:06d}.SH" for i in range(11)]},
            }],
        })


def test_plan_rejects_excessive_date_range():
    with pytest.raises(ValueError, match="date range invalid"):
        MODULE.validate_plan({
            "calls": [{
                "endpoint": "get_market_data",
                "parameters": {
                    "stock_list": ["600000.SH"],
                    "start_time": "19600101",
                    "end_time": "20261218",
                },
            }],
        })


def test_json_safe_preserves_dataframe_like_index_columns_and_dtypes():
    class Index:
        name = "TradeDate"
        def tolist(self):
            return ["2026-12-18"]

    class Columns:
        def tolist(self):
            return ["Close"]

    class Frame:
        index = Index()
        columns = Columns()
        dtypes = {"Close": "float64"}
        def to_dict(self, orient=None):
            assert orient == "records"
            return [{"Close": 10.5}]

    result = MODULE.json_safe(Frame())
    assert result == {
        "__type__": "dataframe",
        "index_name": "TradeDate",
        "index": ["2026-12-18"],
        "columns": ["Close"],
        "dtypes": {"Close": "float64"},
        "records": [{"Close": 10.5}],
    }


def test_repository_phase_profiles_validate():
    config_root = Path(__file__).resolve().parents[2] / "configs" / "tqcenter"
    for name in (
        "evidence-phase-1.json",
        "evidence-phase-1b-adjustment.json",
        "evidence-phase-2.json",
    ):
        plan = __import__("json").loads((config_root / name).read_text(encoding="utf-8"))
        assert MODULE.validate_plan(plan)


def test_plan_accepts_positional_arguments():
    calls = MODULE.validate_plan({
        "calls": [{
            "endpoint": "get_divid_factors",
            "args": ["600000.SH", "20200101", "20261218"],
            "parameters": {},
        }],
    })
    assert calls[0]["args"][0] == "600000.SH"


def test_phase_one_evidence_profile_covers_stock_and_index_market_data():
    config_root = Path(__file__).resolve().parents[2] / "configs" / "tqcenter"
    plan = __import__("json").loads(
        (config_root / "evidence-phase-1.json").read_text(encoding="utf-8")
    )
    calls = MODULE.validate_plan(plan)
    requests = {call["request_id"]: call for call in calls}
    assert {"bars-600000-none", "bars-000001-none", "index-000001-none", "index-399001-none"} <= set(requests)
    for request_id in ("index-000001-none", "index-399001-none"):
        assert requests[request_id]["parameters"]["dividend_type"] == "none"
        assert requests[request_id]["parameters"]["period"] == "1d"
