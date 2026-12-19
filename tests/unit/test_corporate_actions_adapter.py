from datetime import date
from types import SimpleNamespace
import sys
import pytest
from ashare_data.collection.corporate_actions import (
    AKShareDividendDetailCollector, AKShareDividendHistoryCollector,
    BaoStockDividendYearCollector, fetch_akshare_dividend_detail,
    fetch_akshare_dividend_history, fetch_baostock_dividend_year,
    fetch_tqcenter_dividend_factors, TQCenterDividendCollector,
)
import ashare_data.collection.corporate_actions as corporate_actions
from ashare_data.collection.protocol import CollectionRequest
START, END = date(2026, 12, 14), date(2026, 12, 18)


def test_baostock_year_query_is_single_security_and_logs_out(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code, error_msg = "0", ""
        fields = ["dividOperateDate", "dividCashPsBeforeTax"]
        def __init__(self): self.done = False
        def next(self):
            if self.done: return False
            self.done = True
            return True
        def get_row_data(self): return ["2026-12-16", "0.5"]
    fake = SimpleNamespace(login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_dividend_data=lambda **kw: (calls.update(query=kw) or Result()),
        logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    rows = fetch_baostock_dividend_year("600000.SH", 2026)
    assert calls["query"] == {"code": "sh.600000", "year": "2026", "yearType": "operate"}
    assert rows[0]["dividCashPsBeforeTax"] == "0.5"
    assert calls["logout"] is True


def test_baostock_year_type_and_security_are_validated():
    with pytest.raises(ValueError, match="year_type"):
        fetch_baostock_dividend_year("600000.SH", 2026, year_type="all")
    with pytest.raises(ValueError, match="exchange suffix"):
        fetch_baostock_dividend_year("600000", 2026)


def test_akshare_requires_known_ex_date_and_uses_detail_only(monkeypatch):
    calls = {}
    class Frame:
        empty = False
        index = [0]
        def to_dict(self, orient): return [{"item": "税前红利", "value": "0.5"}]
    fake = SimpleNamespace(stock_history_dividend_detail=lambda **kw: (calls.update(kw) or Frame()))
    monkeypatch.setitem(sys.modules, "akshare", fake)
    rows = fetch_akshare_dividend_detail("600000.SH", date(2026, 12, 16))
    assert calls == {"symbol": "600000", "indicator": "分红", "date": "2026-12-16"}
    assert rows[0]["source_payload"]["value"] == "0.5"


def test_tqcenter_is_injected_and_accepts_long_date_ranges():
    calls = {}
    def fetch(*args):
        calls["args"] = args
        return [{"Date": "2026-12-16", "Type": 1, "Bonus": 5.0}]
    rows = fetch_tqcenter_dividend_factors(fetch, "600000.SH", date(2026,1,1), date(2026,12,31))
    assert calls == {"args": ("600000.SH", "20260101", "20261231")}
    assert rows[0]["source_payload"]["Bonus"] == 5.0


def test_tqcenter_rejects_duplicate_and_out_of_range_dates():
    with pytest.raises(ValueError, match="duplicate"):
        fetch_tqcenter_dividend_factors(lambda *_: [{"Date":"2026-12-16"},{"Date":"2026-12-16"}],
                                        "600000.SH", START, END)
    with pytest.raises(ValueError, match="outside"):
        fetch_tqcenter_dividend_factors(lambda *_: [{"Date":"2026-12-19"}],
                                        "600000.SH", START, END)


def test_collectors_reject_unbounded_akshare_history_and_accept_multiple_securities():
    collector = AKShareDividendDetailCollector()
    req = CollectionRequest("akshare", "corporate_actions_raw", "ca-ak",
                            security_codes=("600000.SH",))
    with pytest.raises(ValueError, match="known ex_date"):
        collector.collect(req)
    tq = TQCenterDividendCollector(lambda *_: [])
    req = CollectionRequest("tqcenter", "corporate_actions_raw", "ca-tq",
                            security_codes=("600000.SH",), start_date=START, end_date=END)
    assert tq.collect(req) == []


def test_baostock_collector_fans_out_multiple_securities(monkeypatch):
    calls = []
    def fake_fetch(code, year, *, year_type):
        calls.append((code, year, year_type))
        return [{"dividOperateDate": f"{year}-06-01"}]
    monkeypatch.setattr(corporate_actions, "fetch_baostock_dividend_year", fake_fetch)
    collector = BaoStockDividendYearCollector()
    request = CollectionRequest("baostock", "corporate_actions_raw", "ca-bs",
        security_codes=("600000.SH", "000001.SZ"), parameters={"year": 2025})
    rows = collector.collect(request)
    assert calls == [("600000.SH", 2025, "operate"), ("000001.SZ", 2025, "operate")]
    assert [row["security_code"] for row in rows] == ["600000.SH", "000001.SZ"]


def test_akshare_history_uses_cninfo_per_security_and_preserves_source_rows(monkeypatch):
    calls = []
    class Frame:
        empty = False
        def to_dict(self, orient):
            assert orient == "records"
            return [{"实施方案公告日期": "2025-06-01", "除权日": "2025-06-10", "派息比例": 2.0}]
    def fake_history(*, symbol):
        calls.append(symbol)
        return Frame()
    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_dividend_cninfo=fake_history))
    rows = fetch_akshare_dividend_history("600000.SH")
    assert calls == ["600000"]
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["source_endpoint"] == "stock_dividend_cninfo"
    assert rows[0]["source_payload"]["除权日"] == "2025-06-10"


def test_akshare_history_collector_fans_out_multiple_securities(monkeypatch):
    calls = []
    def fake_history(code):
        calls.append(code)
        return [{"security_code": code, "source_payload": {"除权日": "2025-06-10"}}]
    monkeypatch.setattr(corporate_actions, "fetch_akshare_dividend_history", fake_history)
    collector = AKShareDividendHistoryCollector()
    request = CollectionRequest("akshare", "corporate_actions_raw", "ca-ak-history",
        security_codes=("600000.SH", "000001.SZ"))
    rows = collector.collect(request)
    assert calls == ["600000.SH", "000001.SZ"]
    assert [row["security_code"] for row in rows] == ["600000.SH", "000001.SZ"]


def test_akshare_detail_collector_fans_out_multiple_securities(monkeypatch):
    calls = []
    def fake_detail(code, ex_date, *, indicator):
        calls.append((code, ex_date, indicator))
        return [{"security_code": code, "requested_ex_date": ex_date.isoformat()}]
    monkeypatch.setattr(corporate_actions, "fetch_akshare_dividend_detail", fake_detail)
    collector = AKShareDividendDetailCollector()
    request = CollectionRequest("akshare", "corporate_actions_raw", "ca-ak-detail",
        security_codes=("600000.SH", "000001.SZ"),
        parameters={"ex_date": date(2025, 6, 10), "indicator": "分红"})
    rows = collector.collect(request)
    assert [item[0] for item in calls] == ["600000.SH", "000001.SZ"]
    assert len(rows) == 2



def test_cninfo_live_row_audit_checks_dates_ratios_and_duplicates():
    from pathlib import Path
    from runpy import run_path
    audit_cninfo_dividend_rows = run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "smoke_corporate_actions.py"))["audit_cninfo_dividend_rows"]

    rows = [
        {"source_payload": {
            "实施方案公告日期": "2025-06-01",
            "报告时间": "2024-12-31",
            "股权登记日": "2025-06-09",
            "除权日": "2025-06-10",
            "派息日": "2025-06-10",
            "股份到账日": "2025-06-10",
            "派息比例": "0.5",
            "送股比例": "0",
            "转增比例": "0",
        }},
        {"source_payload": {
            "实施方案公告日期": "2024-06-01",
            "除权日": "2024-06-10",
            "派息比例": "1.2",
        }},
    ]
    audit = audit_cninfo_dividend_rows(rows)
    assert audit["quality_status"] == "pass"
    assert audit["rows"] == 2
    assert audit["unique_source_rows"] == 2
    assert audit["date_field_checks"]["除权日"]["non_empty"] == 2
    assert audit["ratio_field_checks"]["派息比例"]["non_empty"] == 2
    assert audit["unit_interpretation"] == "not_performed_source_values_preserved"


def test_cninfo_live_row_audit_flags_invalid_nonempty_values_and_duplicates():
    from pathlib import Path
    from runpy import run_path
    audit_cninfo_dividend_rows = run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "smoke_corporate_actions.py"))["audit_cninfo_dividend_rows"]

    payload = {"source_payload": {"除权日": "not-a-date", "派息比例": "unknown"}}
    audit = audit_cninfo_dividend_rows([payload, payload])
    assert audit["quality_status"] == "fail"
    assert audit["duplicate_source_rows"] == 1
    assert audit["date_field_checks"]["除权日"]["invalid"] == 2
    assert audit["ratio_field_checks"]["派息比例"]["invalid"] == 2



def test_cninfo_audit_treats_report_time_as_label_and_flags_epoch_dates():
    from pathlib import Path
    from runpy import run_path
    audit = run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "smoke_corporate_actions.py"))["audit_cninfo_dividend_rows"]
    result = audit([{
        "source_payload": {
            "实施方案公告日期": "1970-01-01",
            "报告时间": "2015年报",
            "分红类型": "年度分红",
            "实施方案分红说明": "10派1元（含税）",
            "派息比例": "1",
        }
    }])
    assert result["date_field_checks"]["实施方案公告日期"]["invalid"] == 1
    assert result["label_field_checks"]["报告时间"]["non_empty"] == 1
    assert result["quality_status"] == "fail"



def test_baostock_dividend_year_stops_at_max_rows(monkeypatch):
    calls = {"logout": False}
    class Result:
        error_code, error_msg = "0", ""
        fields = ["dividOperateDate", "dividCashPsBeforeTax"]
        def __init__(self): self.index = 0
        def next(self):
            self.index += 1
            return self.index <= 2
        def get_row_data(self): return [f"2025-06-0{self.index}", "0.5"]
    fake = SimpleNamespace(login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        query_dividend_data=lambda **kw: Result(),
        logout=lambda: calls.update(logout=True))
    monkeypatch.setitem(sys.modules, "baostock", fake)
    with pytest.raises(ValueError, match="more than 1 rows"):
        fetch_baostock_dividend_year("600000.SH", 2025, max_rows=1)
    assert calls["logout"] is True


def test_akshare_dividend_detail_rejects_response_above_max_rows(monkeypatch):
    class Frame:
        empty = False
        def to_dict(self, orient):
            return [{"value": "0.5"}, {"value": "0.6"}]
    fake = SimpleNamespace(stock_history_dividend_detail=lambda **kw: Frame())
    monkeypatch.setitem(sys.modules, "akshare", fake)
    with pytest.raises(ValueError, match="more than 1 dividend rows"):
        fetch_akshare_dividend_detail(
            "600000.SH", date(2026, 12, 16), max_rows=1
        )


def test_tqcenter_dividend_dataframe_date_index_is_preserved():
    import pandas as pd

    frame = pd.DataFrame(
        {"Type": [1], "Bonus": [5.0], "AllotPrice": [0.0],
         "ShareBonus": [4.0], "Allotment": [0.0]},
        index=pd.to_datetime(["2026-06-15"]),
    )
    frame.index.name = "Date"
    rows = fetch_tqcenter_dividend_factors(
        lambda *_: frame, "600000.SH", date(2026, 1, 1), date(2026, 12, 31),
    )
    assert rows[0]["ex_date"] == "2026-06-15"
    assert str(rows[0]["source_payload"]["Date"])[:10] == "2026-06-15"
    assert rows[0]["source_payload"]["Bonus"] == 5.0


def test_tqcenter_dividend_max_rows_and_native_collector(monkeypatch):
    from ashare_data.collection import tqcenter_client

    with pytest.raises(ValueError, match="more than 1"):
        fetch_tqcenter_dividend_factors(
            lambda *_: [
                {"Date": "2026-06-15"}, {"Date": "2026-07-15"},
            ],
            "600000.SH", date(2026, 1, 1), date(2026, 12, 31), max_rows=1,
        )

    calls = []
    class FakeTQ:
        def get_divid_factors(self, *args):
            calls.append(args)
            return [{"Date": "2026-06-15", "Type": 1, "Bonus": 5.0}]

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    collector = TQCenterDividendCollector(initialize_path="C:/tdx/ca.py")
    request = CollectionRequest(
        "tqcenter", "corporate_actions_raw", "ca-tq-native",
        security_codes=("600000.SH",), start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31), parameters={"max_rows": 10},
    )
    rows = collector.collect(request)
    assert calls == [("600000.SH", "20260101", "20261231")]
    assert rows[0]["source_payload"]["Bonus"] == 5.0


def test_tqcenter_corporate_action_pipeline_chunks_large_security_universe():
    from ashare_data.corporate_actions_pipeline import TQCenterCorporateActionAdapter

    calls = []
    def fetch(code, start, end):
        calls.append(code)
        return []
    codes = tuple(f"{value:06d}.SZ" for value in range(1, 12))
    adapter = TQCenterCorporateActionAdapter(fetch)
    rows = adapter.collect(
        codes, start_date=START, end_date=END, run_id="tq-ca-chunking",
    )
    assert rows == []
    assert calls == list(codes)


def test_corporate_action_pipeline_can_opt_in_to_native_tqcenter(monkeypatch):
    from ashare_data.collection import tqcenter_client
    from ashare_data.corporate_actions_pipeline import CorporateActionReconciliationPipeline

    calls = []
    class FakeTQ:
        def get_divid_factors(self, *args):
            calls.append(args)
            return [{"Date": "2026-06-15", "Type": 1, "Bonus": 5.0}]

    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: FakeTQ())
    adapters = CorporateActionReconciliationPipeline.default_adapters(
        tq_include=True, tq_initialize_path="C:/tdx/corporate.py",
    )
    rows = adapters["tqcenter"].collect(
        ("600000.SH",), start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31), run_id="tq-ca-native-pipeline",
    )
    assert calls == [("600000.SH", "20260101", "20261231")]
    assert rows[0]["ex_date"] == "2026-06-15"
