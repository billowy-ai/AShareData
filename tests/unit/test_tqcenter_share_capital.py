from datetime import date

import pytest

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.share_capital import (
    TQCenterShareCapitalCollector,
    fetch_tqcenter_share_capital_by_date,
    fetch_tqcenter_share_capital_on_dates,
)


def test_tqcenter_share_capital_range_query_preserves_raw_values_and_bounds():
    calls = []
    def fetch(**kwargs):
        calls.append(kwargs)
        return [
            {"Date": 20260102.0, "Zgb": 200000000.0, "Ltgb": 150000000.0},
            {"Date": 20260101, "Zgb": "200000000", "Ltgb": "150000000"},
        ]

    rows = fetch_tqcenter_share_capital_by_date(
        fetch, "600000.SH", date(2026, 1, 1), date(2026, 1, 2),
    )
    assert calls == [{
        "stock_code": "600000.SH",
        "start_date": "20260101",
        "end_date": "20260102",
    }]
    assert [row["share_capital_date"] for row in rows] == [
        "2026-01-01", "2026-01-02",
    ]
    assert rows[0]["source_payload"]["Zgb"] == "200000000"
    assert rows[0]["source_endpoint"] == "get_gb_info_by_date"


def test_tqcenter_share_capital_rejects_invalid_or_out_of_range_rows():
    with pytest.raises(ValueError, match="outside requested range"):
        fetch_tqcenter_share_capital_by_date(
            lambda **_: [{"Date": 20260103, "Zgb": 2, "Ltgb": 1}],
            "600000.SH", date(2026, 1, 1), date(2026, 1, 2),
        )
    with pytest.raises(ValueError, match="duplicate"):
        fetch_tqcenter_share_capital_by_date(
            lambda **_: [
                {"Date": 20260101, "Zgb": 2, "Ltgb": 1},
                {"Date": 20260101, "Zgb": 2, "Ltgb": 1},
            ],
            "600000.SH", date(2026, 1, 1), date(2026, 1, 2),
        )
    with pytest.raises(ValueError, match="requires Date"):
        fetch_tqcenter_share_capital_by_date(
            lambda **_: [{"Date": 20260101, "Zgb": 2}],
            "600000.SH", date(2026, 1, 1), date(2026, 1, 2),
        )
    with pytest.raises(ValueError, match="finite and non-negative"):
        fetch_tqcenter_share_capital_by_date(
            lambda **_: [{"Date": 20260101, "Zgb": float("nan"), "Ltgb": 1}],
            "600000.SH", date(2026, 1, 1), date(2026, 1, 2),
        )


def test_tqcenter_share_capital_selected_dates_are_sorted_and_count_is_validated():
    calls = []
    dates = [date(2026, 1, 1), date(2026, 2, 1)]
    def fetch(**kwargs):
        calls.append(kwargs)
        return [
            {"Date": 20260101, "Zgb": 2, "Ltgb": 1},
            {"Date": 20260201, "Zgb": 3, "Ltgb": 2},
        ]

    rows = fetch_tqcenter_share_capital_on_dates(
        fetch, "600000.SH", dates, count=2,
    )
    assert len(rows) == 2
    assert calls == [{
        "stock_code": "600000.SH",
        "date_list": ["20260101", "20260201"],
        "count": 2,
    }]
    with pytest.raises(ValueError, match="unique and ascending"):
        fetch_tqcenter_share_capital_on_dates(fetch, "600000.SH", dates[::-1])
    with pytest.raises(ValueError, match="count"):
        fetch_tqcenter_share_capital_on_dates(fetch, "600000.SH", dates, count=3)


def test_tqcenter_share_capital_collector_uses_bounded_requests_and_explicit_mode():
    calls = []
    def fetch(**kwargs):
        calls.append(kwargs)
        return [{"Date": 20260101, "Zgb": 2, "Ltgb": 1}]

    collector = TQCenterShareCapitalCollector(get_gb_info_by_date=fetch)
    request = CollectionRequest(
        "tqcenter", "share_capital_raw", "tq-share-capital-range",
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 2),
        security_codes=("600000.SH",),
        parameters={"query_mode": "range", "max_rows": 10},
    )
    rows = list(collector.collect(request))
    assert len(rows) == 1
    assert rows[0]["security_code"] == "600000.SH"
    assert calls[0]["stock_code"] == "600000.SH"

    wrong = CollectionRequest(
        "tqcenter", "share_capital_raw", "tq-share-capital-no-range",
        security_codes=("600000.SH",),
    )
    with pytest.raises(ValueError, match="explicit start_date"):
        collector.collect(wrong)


def test_manual_tqcenter_share_capital_smoke_is_bounded_and_reports_unverified_units(
    monkeypatch, capsys,
):
    import importlib.util
    import json
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    script = root / "scripts/smoke_tqcenter_share_capital.py"
    spec = importlib.util.spec_from_file_location("smoke_tqcenter_share_capital_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeCollector:
        def __init__(self, **kwargs):
            pass
        def collect(self, request):
            assert request.security_codes == ("600000.SH",)
            assert request.parameters["max_rows"] == 25
            return [{
                "security_code": "600000.SH",
                "share_capital_date": "2026-01-01",
                "source_endpoint": "get_gb_info_by_date",
                "source_payload": {"Date": 20260101, "Zgb": 2, "Ltgb": 1},
            }]

    monkeypatch.setattr(module, "TQCenterShareCapitalCollector", FakeCollector)
    monkeypatch.setattr(sys, "argv", [
        "smoke_tqcenter_share_capital.py",
        "--security-code", "600000.SH",
        "--start-date", "2026-01-01",
        "--end-date", "2026-01-10",
        "--max-rows", "25",
    ])
    module.main()
    result = json.loads(capsys.readouterr().out)
    assert result["row_count"] == 1
    assert result["unit_status"] == "unverified_raw_provider_values"
    assert result["historical_coverage_status"] == "not_verified"


def test_tqcenter_share_capital_collector_uses_shared_native_client(monkeypatch):
    from ashare_data.collection import tqcenter_client

    calls = []
    class FakeTQ:
        def get_gb_info_by_date(self, **kwargs):
            calls.append(kwargs)
            return [{"Date": 20260101, "Zgb": 2, "Ltgb": 1}]

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    collector = TQCenterShareCapitalCollector(initialize_path="C:/tdx/share.py")
    request = CollectionRequest(
        "tqcenter", "share_capital_raw", "tq-share-capital-native",
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 2),
        security_codes=("600000.SH",),
    )
    rows = list(collector.collect(request))
    assert rows[0]["source_payload"]["Zgb"] == 2
    assert calls == [{
        "stock_code": "600000.SH",
        "start_date": "20260101",
        "end_date": "20260102",
    }]


def test_tqcenter_selected_date_query_rejects_unrequested_dates():
    with pytest.raises(ValueError, match="unrequested"):
        fetch_tqcenter_share_capital_on_dates(
            lambda **_: [{"Date": 20260102, "Zgb": 2, "Ltgb": 1}],
            "600000.SH", [date(2026, 1, 1)],
        )
