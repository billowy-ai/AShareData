from datetime import date, datetime, timezone
import json
from pathlib import Path

import pytest

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.tdx_f10 import (
    TdxF10AdjustmentCollector, TdxF10Client, TdxF10ValuationCollector,
    fetch_tdx_f10_current, normalize_tdx_f10_adjustments, normalize_tdx_f10_valuation,
)


def page(rows, total):
    return {"ResultSets": [{"Content": rows}, {"ColName": ["zs"], "Content": [[total]]}]}


def test_members_paginates_and_rejects_repeated_pages(monkeypatch):
    client = TdxF10Client()
    pages = [page([["600000", "A", "2020-01-01", "1"]], 2),
             page([["000001", "B", "2021-01-01", "0"]], 2)]
    monkeypatch.setattr(client, "post", lambda entry, params: pages[params[2] - 1])
    assert len(client.members("000300.SH", "001", page_size=1)) == 2
    monkeypatch.setattr(client, "post", lambda entry, params: pages[0])
    with pytest.raises(RuntimeError, match="duplicate"):
        client.members("000300.SH", "001", page_size=1)


def test_members_rejects_missing_total_and_incomplete_page(monkeypatch):
    client = TdxF10Client()
    monkeypatch.setattr(client, "post", lambda *args: {"ResultSets": [{"Content": []}]})
    with pytest.raises(RuntimeError, match="total"):
        client.members("000300.SH", "002")
    monkeypatch.setattr(client, "post", lambda *args: page([], 3))
    with pytest.raises(RuntimeError, match="incomplete"):
        client.members("000300.SH", "002")


def test_adjustments_keep_source_dates_and_flag():
    raw = [{"index_code": "000300.SH", "row": ["000001", "平安银行", "2005-04-08", "2020-06-15", "0"]}]
    rows = normalize_tdx_f10_adjustments(raw, collected_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert rows[0]["member_code"] == "000001.SZ"
    assert rows[0]["reported_out_date"] == date(2020, 6, 15)
    assert rows[0]["provider_flag"] == "0"
    assert "available_at" not in rows[0]
    with pytest.raises(ValueError, match="duplicate"):
        normalize_tdx_f10_adjustments(raw + raw)
    raw[0]["row"][3] = "2000-01-01"
    with pytest.raises(ValueError, match="precedes"):
        normalize_tdx_f10_adjustments(raw)


def test_current_is_not_historical():
    with pytest.raises(ValueError, match="historical"):
        fetch_tdx_f10_current("000300.SH", date(2000, 1, 1))


def test_valuation_merges_native_series_and_preserves_negative():
    raw = [
        {"index_code": "000300.SH", "kind": "003", "row": [0, 0, "2024-01-02", "-2.5", "--"]},
        {"index_code": "000300.SH", "kind": "004", "row": ["2024-01-02", "12.3"]},
    ]
    rows = normalize_tdx_f10_valuation(raw)
    assert rows[0]["pe"] < 0 and rows[0]["pcf"] is None and rows[0]["pe_ttm"] > 12
    with pytest.raises(ValueError, match="duplicate"):
        normalize_tdx_f10_valuation(raw + raw)


def test_collectors_bound_dates_and_reject_empty():
    class Client:
        def members(self, *args):
            return []

        def valuation(self, code, kind, period):
            return [[0, 0, "2024-01-02", "1", "2"]] if kind == "003" else [["2024-01-02", "3"]]

    request = CollectionRequest("tdx_f10", "index_constituent_adjustments", "a", security_codes=("000300.SH",))
    with pytest.raises(ValueError, match="empty"):
        list(TdxF10AdjustmentCollector(Client()).collect(request))
    request = CollectionRequest("tdx_f10", "index_valuation_daily", "v", date(2024, 1, 2),
                                date(2024, 1, 2), ("000300.SH",))
    assert len(list(TdxF10ValuationCollector(Client()).collect(request))) == 2


def test_recorded_public_gateway_sample():
    path = Path(__file__).resolve().parents[1] / "fixtures" / "tdx_f10_000016.json"
    sample = json.loads(path.read_text(encoding="utf-8"))
    current = sample["queries"]["current"]
    adjustments = sample["queries"]["adjustments"]
    assert len(current["rows"]) == current["total"] == 50
    assert len(adjustments["rows"]) == adjustments["total"] == 28
    normalized = normalize_tdx_f10_adjustments([
        {"index_code": sample["index_code"], "row": row} for row in adjustments["rows"]
    ])
    assert len(normalized) == 28


def test_members_accepts_total_only_on_first_page(monkeypatch):
    client = TdxF10Client()
    pages = [page([["600000", "A", "2020-01-01", "1"]], 2),
             {"ResultSets": [{"Content": [["000001", "B", "2021-01-01", "0"]]}]}]
    monkeypatch.setattr(client, "post", lambda entry, params: pages[params[2] - 1])
    assert len(client.members("000300.SH", "001", page_size=1)) == 2
