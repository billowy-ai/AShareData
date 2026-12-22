from datetime import date, datetime, timezone

import pytest

from ashare_data.calendar import (
    audit_trade_calendar_coverage, is_market_open, reconcile_market_trade_calendar, is_security_suspended, normalize_trade_calendar,
    normalize_trading_status_events,
)
from ashare_data.market_data import normalize_stock_daily

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def test_calendar_is_bounded_sorted_and_parses_boolean():
    rows = normalize_trade_calendar([
        {"d": "2026-01-05", "open": "1"},
        {"d": "2026-01-02", "open": "0"},
    ], market="CN", source="fixture", collected_at=NOW,
       start_date=date(2026, 1, 1), end_date=date(2026, 1, 10),
       date_column="d", open_column="open")
    assert [r["trade_date"] for r in rows] == [date(2026, 1, 2), date(2026, 1, 5)]
    assert is_market_open(rows, "CN", date(2026, 1, 5)) is True
    assert is_market_open(rows, "CN", date(2026, 1, 3)) is None


def test_calendar_rejects_out_of_range_duplicate_and_ambiguous_boolean():
    args = dict(market="CN", source="fixture", collected_at=NOW,
                start_date=date(2026, 1, 1), end_date=date(2026, 1, 5))
    with pytest.raises(ValueError, match="outside"):
        normalize_trade_calendar([{"trade_date": "2025-12-31", "is_open": True}], **args)
    with pytest.raises(ValueError, match="duplicate"):
        normalize_trade_calendar([
            {"trade_date": "2026-01-02", "is_open": True},
            {"trade_date": "2026-01-02", "is_open": True}], **args)
    with pytest.raises(ValueError, match="unsupported"):
        normalize_trade_calendar([{"trade_date": "2026-01-02", "is_open": "maybe"}], **args)


def test_suspend_resume_reconstruction_is_explicit_and_pit():
    events = normalize_trading_status_events([
        {"security_code": "600000.SH", "status_type": "suspended",
         "effective_date": "2026-01-02", "announcement_date": "2026-01-01"},
        {"security_code": "600000.SH", "status_type": "resumed",
         "effective_date": "2026-01-05"},
    ], source="fixture", collected_at=NOW)
    assert is_security_suspended(events, "600000.SH", date(2026, 1, 3)) is True
    assert is_security_suspended(events, "600000.SH", date(2026, 1, 6)) is False
    assert is_security_suspended(events, "000001.SZ", date(2026, 1, 3)) is None


def test_status_event_rejects_wrong_security_and_bad_interval():
    with pytest.raises(ValueError, match="different security"):
        normalize_trading_status_events([{
            "security_code": "000001.SZ", "status_type": "suspended",
            "effective_date": "2026-01-02",
        }], source="fixture", collected_at=NOW, security_code_value="600000.SH")
    with pytest.raises(ValueError, match="later"):
        normalize_trading_status_events([{
            "security_code": "600000.SH", "status_type": "suspended",
            "effective_date": "2026-01-02", "end_date": "2026-01-02",
        }], source="fixture", collected_at=NOW)


def test_stock_daily_normalizes_units_and_requires_unadjusted_bars():
    rows = normalize_stock_daily([{
        "date": "2026-01-02", "o": 10, "h": 11, "l": 9, "c": 10.5,
        "v": 12, "a": 123.45,
    }], security="600000.SH", source="fixture", collected_at=NOW,
       start_date=date(2026, 1, 1), end_date=date(2026, 1, 5),
       columns={"trade_date": "date", "open": "o", "high": "h", "low": "l",
                "close": "c", "volume": "v", "turnover": "a"},
       volume_unit="lot", turnover_unit="10k_CNY")
    assert rows[0]["volume"] == 1200
    assert rows[0]["turnover"] == 1234500
    assert rows[0]["close"] == 10.5
    with pytest.raises(ValueError, match="unadjusted"):
        normalize_stock_daily([], security="600000.SH", source="fixture",
            collected_at=NOW, start_date=date(2026, 1, 1), end_date=date(2026, 1, 5),
            volume_unit="share", turnover_unit="CNY", adjustment="qfq")


def test_stock_daily_rejects_bad_ohlc_and_dates():
    args = dict(security="600000.SH", source="fixture", collected_at=NOW,
                start_date=date(2026, 1, 1), end_date=date(2026, 1, 5),
                volume_unit="share", turnover_unit="CNY")
    with pytest.raises(ValueError, match="OHLC"):
        normalize_stock_daily([{"trade_date": "2026-01-02", "open": 10, "high": 9,
            "low": 8, "close": 9, "volume": 1, "turnover": 1}], **args)
    with pytest.raises(ValueError, match="outside"):
        normalize_stock_daily([{"trade_date": "2025-12-31"}], **args)

def test_market_calendar_merge_conflict_and_supplementary_open():
    rows,warnings=reconcile_market_trade_calendar({
      "baostock":[{"calendar_date":"2026-01-02","is_trading_day":"0"}],
      "akshare":[{"calendar_date":"2026-01-02","is_trading_day":"1"},{"calendar_date":"2026-01-05","is_trading_day":"1"}],
      "tqcenter":[{"calendar_date":"2026-01-05","is_trading_day":"1"}]},
      market="CN",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,1,10))
    by_date={r["trade_date"]:r for r in rows}
    assert by_date[date(2026,1,2)]["is_open"] is False
    assert by_date[date(2026,1,5)]["source"]=="akshare+tqcenter"
    assert len(warnings)==2



def test_calendar_coverage_reports_unknown_dates_without_inventing_closed_days():
    sources = {
        "baostock": [
            {"calendar_date": "2026-01-02", "is_trading_day": "0"},
            {"calendar_date": "2026-01-05", "is_trading_day": "1"},
        ],
        "akshare": [
            {"calendar_date": "2026-01-05", "is_trading_day": "1"},
        ],
        "tqcenter": [
            {"calendar_date": "2026-01-05", "is_trading_day": "1"},
        ],
    }
    rows, warnings = reconcile_market_trade_calendar(
        sources, market="CN", collected_at=NOW,
        start_date=date(2026, 1, 2), end_date=date(2026, 1, 6),
        primary_source="tqcenter",
    )
    report = audit_trade_calendar_coverage(
        sources, rows, market="CN",
        start_date=date(2026, 1, 2), end_date=date(2026, 1, 6),
        baseline_source="baostock",
    )
    by_date = {row["trade_date"]: row for row in rows}
    assert by_date[date(2026, 1, 2)]["is_open"] is False
    assert date(2026, 1, 3) not in by_date
    assert report["absence_means_closed"] is False
    assert report["unknown_dates"] == 3
    assert report["baseline_unobserved_dates"] == 3
    assert report["sources"]["tqcenter"]["closed_dates"] == 0


def test_calendar_coverage_requires_explicit_baseline_and_valid_scope():
    with pytest.raises(ValueError, match="baseline source"):
        audit_trade_calendar_coverage(
            {"akshare": []}, [], market="CN",
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 2),
        )
    with pytest.raises(ValueError, match="start_date"):
        audit_trade_calendar_coverage(
            {"baostock": []}, [], market="CN",
            start_date=date(2026, 1, 2), end_date=date(2026, 1, 1),
        )



def test_calendar_reconciliation_applies_explicit_closed_evidence_before_open_only_sources():
    sources = {
        "tqcenter": [],
        "baostock": [{"calendar_date": "2026-01-02", "is_trading_day": "0"}],
        "akshare": [{"calendar_date": "2026-01-02", "is_trading_day": "1"}],
    }
    rows, warnings = reconcile_market_trade_calendar(
        sources, market="CN", collected_at=NOW,
        start_date=date(2026, 1, 2), end_date=date(2026, 1, 2),
        primary_source="tqcenter",
    )
    assert rows[0]["is_open"] is False
    assert rows[0]["source"] == "baostock"
    assert warnings[0]["warning"] == "supplementary_open_conflicts_with_explicit_closed"


def test_suspension_interval_ends_without_a_separate_resume_event():
    events = normalize_trading_status_events([{
        "security_code": "600000.SH", "status_type": "suspended",
        "effective_date": "2026-01-02", "end_date": "2026-01-05",
    }], source="fixture", collected_at=NOW)
    assert is_security_suspended(events, "600000.SH", date(2026, 1, 4)) is True
    assert is_security_suspended(events, "600000.SH", date(2026, 1, 5)) is False



def test_calendar_reconciliation_reports_missing_primary_date_for_any_supplementary_open():
    sources = {
        "baostock": [],
        "tqcenter": [{"calendar_date": "2026-01-05", "is_trading_day": "1"}],
        "akshare": [],
    }
    rows, warnings = reconcile_market_trade_calendar(
        sources, market="CN", collected_at=NOW,
        start_date=date(2026, 1, 5), end_date=date(2026, 1, 5),
        primary_source="baostock",
    )
    assert rows[0]["is_open"] is True
    assert warnings[0]["warning"] == "primary_date_missing"
    assert warnings[0]["primary_source"] == "baostock"



def test_calendar_health_report_separates_unknown_dates_and_conflicts():
    from ashare_data.calendar import build_trade_calendar_health_report

    coverage = {
        "market": "CN", "requested_start_date": "2026-01-01",
        "requested_end_date": "2026-01-03", "requested_calendar_days": 3,
        "published_dates": 2, "unknown_dates": 1,
        "baseline_source": "baostock", "baseline_observed_dates": 3,
        "baseline_unobserved_dates": 0, "sources": {},
    }
    report = build_trade_calendar_health_report(coverage, [{
        "warning": "supplementary_open_conflicts_with_explicit_closed",
        "trade_date": "2026-01-02",
    }])
    assert report["status"] == "warning"
    assert report["unknown_dates"] == 1
    assert report["conflict_warning_count"] == 1
    assert report["absence_means_closed"] is False


def test_calendar_health_report_errors_when_baseline_has_gaps():
    from ashare_data.calendar import build_trade_calendar_health_report

    report = build_trade_calendar_health_report({
        "requested_calendar_days": 10, "published_dates": 8,
        "unknown_dates": 2, "baseline_source": "baostock",
        "baseline_observed_dates": 7, "baseline_unobserved_dates": 3,
        "sources": {},
    }, [])
    assert report["status"] == "error"
    assert report["findings"][0]["code"] == "baseline_coverage_gap"


def test_calendar_health_report_rejects_invalid_coverage():
    from ashare_data.calendar import build_trade_calendar_health_report

    with pytest.raises(ValueError, match="positive integer"):
        build_trade_calendar_health_report({
            "requested_calendar_days": 0, "published_dates": 0,
            "unknown_dates": 0, "baseline_source": "baostock",
            "baseline_observed_dates": 0, "baseline_unobserved_dates": 0,
            "sources": {},
        }, [])



def test_trading_status_normalizer_accepts_production_batch_limit():
    rows = normalize_trading_status_events([
        {"security_code": "600000.SH", "status_type": "suspended",
         "effective_date": "2026-01-02", "source_record_id": f"row-{i}"}
        for i in range(101)
    ], source="fixture", collected_at=NOW, max_rows=101)
    assert len(rows) == 101


def test_trading_status_normalizer_rejects_invalid_batch_limit():
    with pytest.raises(ValueError, match="positive integer"):
        normalize_trading_status_events([], source="fixture",
                                        collected_at=NOW, max_rows=0)



def test_trading_status_event_table_requires_source_record_identity():
    from pathlib import Path
    from ashare_data.security_pipeline import build_trading_status_event_table
    from ashare_data.quality.validator import QualityValidator

    root = Path(__file__).resolve().parents[2]
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    rows = [{
        "source": "exchange_notice",
        "source_record_id": "notice-001",
        "security_code": "600000.SH",
        "status_type": "suspended",
        "effective_date": "2026-01-02",
    }]
    table, report = build_trading_status_event_table(
        rows, registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id="status-event-table-test",
    )
    assert table.num_rows == 1
    assert report.passed is True
    assert table["source_record_id"].to_pylist() == ["notice-001"]


def test_trading_status_event_table_rejects_missing_source_record_identity():
    from pathlib import Path
    from ashare_data.security_pipeline import build_trading_status_event_table
    from ashare_data.quality.validator import QualityValidator

    root = Path(__file__).resolve().parents[2]
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    with pytest.raises(ValueError, match="source_record_id"):
        build_trading_status_event_table([{
            "source": "exchange_notice", "security_code": "600000.SH",
            "status_type": "suspended", "effective_date": "2026-01-02",
        }], registry_path=root / "configs/schemas/registry.yaml",
           validator=validator, run_id="status-event-missing-id-test")



def test_trading_status_approval_must_bind_to_exact_parent_evidence():
    from ashare_data.trading_status_pipeline import bind_trading_status_events_to_evidence

    evidence = {
        "cninfo": [{
            "security_code":"600000.SH","source_record_id":"notice-01",
            "announcement_date":date(2026,12,18),
            "source_url":"https://static.cninfo.com.cn/example.pdf",
        }]
    }
    approved = bind_trading_status_events_to_evidence([{
        "source":"cninfo","security_code":"600000.SH",
        "source_record_id":"notice-01","event_type":"trading_suspended",
        "effective_date":"2026-12-21","reason":"reviewed notice",
    }],evidence)
    assert approved[0]["status_type"]=="suspended"
    assert approved[0]["announcement_date"]==date(2026,12,18)


def test_trading_status_approval_rejects_wrong_security_and_unreviewed_event_type():
    from ashare_data.trading_status_pipeline import bind_trading_status_events_to_evidence

    evidence={"cninfo":[{
        "security_code":"600000.SH","source_record_id":"notice-01",
        "announcement_date":date(2026,12,18),
    }]}
    with pytest.raises(ValueError,match="does not match parent evidence"):
        bind_trading_status_events_to_evidence([{
            "source":"cninfo","security_code":"000001.SZ",
            "source_record_id":"notice-01","status_type":"suspended",
            "effective_date":"2026-12-21",
        }],evidence)
    with pytest.raises(ValueError,match="unsupported"):
        bind_trading_status_events_to_evidence([{
            "source":"cninfo","security_code":"600000.SH",
            "source_record_id":"notice-01","status_type":"maybe",
            "effective_date":"2026-12-21",
        }],evidence)



def test_local_trading_status_evidence_import_requires_provenance(tmp_path):
    import json
    from ashare_data.collection.trading_status_evidence import LocalTradingStatusEvidenceCollector
    from ashare_data.collection.protocol import CollectionRequest

    path=tmp_path/"evidence.jsonl"
    path.write_text(json.dumps({
        "security_code":"600000.SH","source_record_id":"notice-02",
        "announcement_date":"2026-12-18","source_url":"https://example.org/notice.pdf",
        "evidence_text":"reviewed suspension notice",
    })+"\n",encoding="utf-8")
    request=CollectionRequest(
        source_id="cninfo",dataset_name="trading_status_evidence_raw",
        run_id="evidence-import-test",start_date=date(2026,12,1),
        end_date=date(2026,12,31),security_codes=("600000.SH",),
        parameters={"input_path":str(path),"imported_at":"2026-12-22T00:00:00+00:00"},
    )
    rows=list(LocalTradingStatusEvidenceCollector().collect(request))
    assert rows[0]["source_record_id"]=="notice-02"
    assert rows[0]["source_endpoint"]=="manual_external_evidence_import"



def test_trading_status_binding_rejects_same_record_id_with_conflicting_document_evidence():
    from ashare_data.trading_status_pipeline import bind_trading_status_events_to_evidence

    evidence = {
        "cninfo": [
            {
                "security_code": "600000.SH", "source_record_id": "notice-dup",
                "announcement_date": date(2026, 12, 18),
                "source_url": "https://example.org/notice",
                "document_sha256": "a" * 64,
            },
            {
                "security_code": "600000.SH", "source_record_id": "notice-dup",
                "announcement_date": date(2026, 12, 18),
                "source_url": "https://example.org/notice",
                "document_sha256": "b" * 64,
            },
        ]
    }
    with pytest.raises(ValueError, match="ambiguous"):
        bind_trading_status_events_to_evidence([{
            "source": "cninfo", "security_code": "600000.SH",
            "source_record_id": "notice-dup", "status_type": "suspended",
            "effective_date": date(2026, 12, 21),
        }], evidence)



def test_security_suspension_reconstruction_rejects_same_day_conflicting_states():
    events = [
        {"security_code": "600000.SH", "status_type": "suspended",
         "effective_date": date(2026, 1, 2)},
        {"security_code": "600000.SH", "status_type": "resumed",
         "effective_date": date(2026, 1, 2)},
    ]
    with pytest.raises(ValueError, match="ambiguous same-day"):
        is_security_suspended(events, "600000.SH", date(2026, 1, 3))
