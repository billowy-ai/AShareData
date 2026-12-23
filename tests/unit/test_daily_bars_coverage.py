from datetime import date

import pytest

from ashare_data.market_data_reconciliation import reconcile_stock_daily_sources


def _row(source):
    return {
        "security_code": "600000.SH", "trade_date": date(2026, 12, 14),
        "open": 10, "high": 11, "low": 9, "close": 10.5,
        "volume": 1200, "turnover": 12345, "source": source,
    }


def test_reconciliation_flags_missing_provider_observation_as_coverage_gap():
    report = reconcile_stock_daily_sources({
        "baostock": [_row("baostock")],
        "akshare": [],
        "tqcenter": [],
    })

    assert report[0]["comparison_status"] == "coverage_gap"
    assert report[0]["source_ids"] == ["baostock"]
    assert report[0]["missing_source_ids"] == ["akshare", "tqcenter"]


def test_reconciliation_keeps_single_source_mode_distinct_from_missing_provider():
    report = reconcile_stock_daily_sources({"baostock": [_row("baostock")]})

    assert report[0]["comparison_status"] == "single_source"
    assert "missing_source_ids" not in report[0]


def test_reconciliation_reports_value_conflict_and_missing_provider_together():
    akshare = _row("akshare")
    akshare["close"] = 10.6
    report = reconcile_stock_daily_sources({
        "baostock": [_row("baostock")],
        "akshare": [akshare],
        "tqcenter": [],
    })

    assert report[0]["comparison_status"] == "mismatch"
    assert report[0]["missing_source_ids"] == ["tqcenter"]
    assert report[0]["field_differences"][0]["field"] == "close"



def test_daily_bar_coverage_uses_security_validity_intervals_and_calendar():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    ranges = {
        "600000.SH": (date(2026, 1, 2), None),
        "000001.SZ": (date(2026, 1, 5), date(2026, 1, 6)),
    }
    rows = [
        {"security_code": "600000.SH", "trade_date": days[0]},
        {"security_code": "600000.SH", "trade_date": days[1]},
        {"security_code": "600000.SH", "trade_date": days[2]},
        {"security_code": "000001.SZ", "trade_date": days[1]},
    ]
    report = audit_stock_daily_coverage(
        {"baostock": rows}, expected_trade_dates=days,
        security_ranges=ranges, calendar_baseline_complete=True,
    )
    source = report["sources"]["baostock"]
    assert report["expected_security_date_pairs"] == 4
    assert source["observed_rows"] == 4
    assert source["missing_rows"] == 0
    assert source["coverage_ratio"] == 1.0
    assert report["absence_means_suspended"] is False


def test_daily_bar_coverage_reports_missing_rows_and_out_of_scope_rows():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"akshare": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 2)},
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 3)},
        ]},
        expected_trade_dates=[date(2026, 1, 2), date(2026, 1, 5)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True, suspension_events_complete=True,
    )
    source = report["sources"]["akshare"]
    assert report["status"] == "coverage_gap"
    assert source["missing_rows"] == 1
    assert source["out_of_scope_rows"] == 1


def test_daily_bar_coverage_does_not_claim_complete_with_unverified_calendar():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"tqcenter": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 2)},
        ]},
        expected_trade_dates=[date(2026, 1, 2)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=False,
    )
    assert report["status"] == "calendar_baseline_unverified"


def test_daily_bar_coverage_rejects_invalid_security_ranges():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    with pytest.raises(ValueError, match="later than"):
        audit_stock_daily_coverage(
            {"baostock": []}, expected_trade_dates=[date(2026, 1, 2)],
            security_ranges={"600000.SH": (date(2026, 1, 2), date(2026, 1, 2))},
            calendar_baseline_complete=True,
        )



def test_preferred_daily_bars_use_tqcenter_first_and_supplement_missing_fields():
    import json
    from ashare_data.market_data_reconciliation import select_preferred_stock_daily

    key = {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)}
    rows = select_preferred_stock_daily({
        "tqcenter": [{**key, "open": 10, "high": 11, "low": 9, "close": None,
                      "volume": 1000, "turnover": None, "source": "tqcenter"}],
        "akshare": [{**key, "open": 10.1, "high": 11.1, "low": 9.1, "close": 10.5,
                     "volume": 1100, "turnover": 10000, "source": "akshare"}],
        "baostock": [{**key, "close": 10.4, "turnover": 9900, "source": "baostock"}],
    })
    row = rows[0]
    assert row["open"] == 10
    assert row["close"] == 10.5
    assert row["turnover"] == 10000
    assert row["reconciliation_status"] == "conflict"
    assert json.loads(row["field_sources_json"])["close"] == "akshare"
    assert json.loads(row["conflicts_json"])[0]["selected_source"] == "tqcenter"


def test_preferred_daily_bars_reject_duplicate_source_observations():
    from ashare_data.market_data_reconciliation import select_preferred_stock_daily

    row = {"security_code": "600000.SH", "trade_date": date(2026, 1, 5),
           "close": 10, "source": "tqcenter"}
    with pytest.raises(ValueError, match="duplicate"):
        select_preferred_stock_daily({"tqcenter": [row, row]})


def test_preferred_daily_bars_reject_naive_collection_timestamp():
    from datetime import datetime
    from ashare_data.market_data_reconciliation import select_preferred_stock_daily

    with pytest.raises(ValueError, match="timezone aware"):
        select_preferred_stock_daily({
            "tqcenter": [{"security_code": "600000.SH", "trade_date": date(2026, 1, 5)}]
        }, collected_at=datetime(2026, 1, 5))



def test_preferred_daily_bars_numeric_equivalence_does_not_create_conflict():
    from ashare_data.market_data_reconciliation import select_preferred_stock_daily

    key = {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)}
    rows = select_preferred_stock_daily({
        "tqcenter": [{**key, "close": 10.0, "source": "tqcenter"}],
        "akshare": [{**key, "close": "10.00", "source": "akshare"}],
    })
    assert rows[0]["reconciliation_status"] == "single_source"
    assert rows[0]["conflicts_json"] == "[]"


def test_preferred_daily_dataset_schema_and_quality_contract():
    from pathlib import Path
    from datetime import datetime, timezone
    from ashare_data.market_data_reconciliation import select_preferred_stock_daily
    from ashare_data.dataset_pipeline import build_dataset_table
    from ashare_data.quality.validator import QualityValidator

    root = Path(__file__).resolve().parents[2]
    rows = select_preferred_stock_daily({
        "tqcenter": [{
            "security_code": "600000.SH", "trade_date": date(2026, 1, 5),
            "open": 10, "high": 11, "low": 9, "close": 10.5,
            "volume": 1000, "turnover": 10000, "source": "tqcenter",
        }]
    }, collected_at=datetime(2026, 1, 6, tzinfo=timezone.utc))
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report = build_dataset_table(
        rows, dataset_name="stock_daily_preferred",
        registry_path=root / "configs/schemas/registry.yaml",
        validator=validator, run_id="preferred-daily-quality-test",
    )
    assert table.num_rows == 1
    assert report.passed is True



def test_daily_bar_coverage_excludes_verified_suspension_intervals():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    report = audit_stock_daily_coverage(
        {"preferred": [
            {"security_code": "600000.SH", "trade_date": days[0]},
            {"security_code": "600000.SH", "trade_date": days[2]},
        ]},
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True,
        suspension_events=[{
            "security_code": "600000.SH", "status_type": "suspended",
            "effective_date": date(2026, 1, 5), "end_date": date(2026, 1, 6),
        }],
        suspension_events_complete=True,
    )
    assert report["status"] == "complete"
    assert report["suspended_security_date_pairs"] == 1
    assert report["sources"]["preferred"]["missing_rows"] == 0


def test_daily_bar_coverage_requires_suspension_baseline_completeness():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"preferred": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 2)},
        ]},
        expected_trade_dates=[date(2026, 1, 2)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True,
    )
    assert report["status"] == "suspension_baseline_unverified"



def test_daily_bar_coverage_does_not_exclude_known_suspension_without_complete_baseline():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5)]
    report = audit_stock_daily_coverage(
        {"preferred": [
            {"security_code": "600000.SH", "trade_date": days[0]},
        ]},
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True,
        suspension_events=[{
            "security_code": "600000.SH", "status_type": "suspended",
            "effective_date": date(2026, 1, 5), "end_date": date(2026, 1, 6),
        }],
        suspension_events_complete=False,
    )
    # The observed missing bar is a concrete coverage gap. The incomplete
    # suspension baseline remains separately visible in the report.
    assert report["status"] == "coverage_gap"
    assert report["suspended_security_date_pairs"] == 0
    assert report["expected_security_date_pairs"] == 2
    assert report["sources"]["preferred"]["missing_rows"] == 1



def test_daily_bar_coverage_reports_observed_gap_even_when_suspension_baseline_is_unverified():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5)]
    report = audit_stock_daily_coverage(
        {"preferred": [
            {"security_code": "600000.SH", "trade_date": days[0]},
        ]},
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True,
        suspension_events=[{
            "security_code": "600000.SH", "status_type": "suspended",
            "effective_date": date(2026, 1, 5), "end_date": date(2026, 1, 6),
        }],
        suspension_events_complete=False,
    )
    assert report["status"] == "coverage_gap"
    assert report["suspension_events_complete"] is False
    assert report["suspended_security_date_pairs"] == 0
    assert report["sources"]["preferred"]["missing_rows"] == 1



def test_daily_bar_coverage_rejects_duplicate_source_rows():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    row = {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)}
    with pytest.raises(ValueError, match="duplicate daily bar"):
        audit_stock_daily_coverage(
            {"tqcenter": [row, row]},
            expected_trade_dates=[date(2026, 1, 5)],
            security_ranges={"600000.SH": (date(2026, 1, 2), None)},
            calendar_baseline_complete=True, suspension_events_complete=True,
        )


def test_daily_bar_coverage_uses_exclusive_listing_and_delisting_boundaries():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]
    report = audit_stock_daily_coverage(
        {"preferred": [
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)},
            {"security_code": "600000.SH", "trade_date": date(2026, 1, 6)},
        ]},
        # Jan 2 is before listing; Jan 7 is valid_to and therefore excluded.
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2026, 1, 5), date(2026, 1, 7))},
        calendar_baseline_complete=True, suspension_events_complete=True,
    )
    source = report["sources"]["preferred"]
    assert report["expected_security_date_pairs"] == 2
    assert source["observed_rows"] == 2
    assert source["missing_rows"] == 0
    assert source["out_of_scope_rows"] == 0
    assert report["status"] == "complete"


def test_daily_bar_coverage_treats_empty_source_response_as_gap_not_suspension():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    report = audit_stock_daily_coverage(
        {"tqcenter": []},
        expected_trade_dates=[date(2026, 1, 5)],
        security_ranges={"600000.SH": (date(2026, 1, 2), None)},
        calendar_baseline_complete=True, suspension_events_complete=True,
    )
    assert report["status"] == "coverage_gap"
    assert report["sources"]["tqcenter"]["missing_rows"] == 1
    assert report["absence_means_suspended"] is False


def test_daily_bar_coverage_rejects_duplicate_expected_calendar_dates():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    with pytest.raises(ValueError, match="contains duplicates"):
        audit_stock_daily_coverage(
            {"preferred": [{"security_code": "600000.SH", "trade_date": date(2026, 1, 5)}]},
            expected_trade_dates=[date(2026, 1, 5), date(2026, 1, 5)],
            security_ranges={"600000.SH": (date(2026, 1, 2), None)},
            calendar_baseline_complete=True, suspension_events_complete=True,
        )



def test_industry_coverage_reports_gap_before_calendar_warning_and_rejects_duplicate_dates():
    from ashare_data.collection.industry import audit_industry_daily_coverage

    identity = ("sw", "2026", "I1")
    report = audit_industry_daily_coverage(
        {"tqcenter": []}, expected_trade_dates=[date(2026, 1, 5)],
        industry_ranges={identity: (date(2020, 1, 1), None)},
        calendar_baseline_complete=False,
    )
    assert report["status"] == "coverage_gap"
    assert report["sources"]["tqcenter"]["missing_rows"] == 1

    with pytest.raises(ValueError, match="contains duplicates"):
        audit_industry_daily_coverage(
            {"tqcenter": []},
            expected_trade_dates=[date(2026, 1, 5), date(2026, 1, 5)],
            industry_ranges={identity: (date(2020, 1, 1), None)},
            calendar_baseline_complete=True,
        )



def test_daily_bar_coverage_reports_per_security_missing_distribution():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    day = date(2026, 1, 5)
    report = audit_stock_daily_coverage(
        {"tqcenter": [{"security_code": "600000.SH", "trade_date": day}]},
        expected_trade_dates=[day],
        security_ranges={
            "600000.SH": (date(2020, 1, 1), None),
            "000001.SZ": (date(2020, 1, 1), None),
            "300750.SZ": (date(2020, 1, 1), None),
        },
        calendar_baseline_complete=True, suspension_events_complete=True,
    )
    source = report["sources"]["tqcenter"]
    assert source["missing_security_count"] == 2
    assert source["fully_missing_security_count"] == 2
    by_code = {item["security_code"]: item for item in source["security_coverage"]}
    assert by_code["600000.SH"]["coverage_ratio"] == 1.0
    assert by_code["000001.SZ"]["coverage_ratio"] == 0.0
    assert by_code["300750.SZ"]["missing_rows"] == 1
    assert [item["security_code"] for item in source["worst_coverage_samples"]] == [
        "000001.SZ", "300750.SZ",
    ]


def test_daily_bar_coverage_reports_partial_security_gap_separately():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 5), date(2026, 1, 6)]
    report = audit_stock_daily_coverage(
        {"tqcenter": [{"security_code": "600000.SH", "trade_date": days[0]}]},
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2020, 1, 1), None)},
        calendar_baseline_complete=True, suspension_events_complete=True,
    )
    source = report["sources"]["tqcenter"]
    assert source["missing_security_count"] == 1
    assert source["fully_missing_security_count"] == 0
    assert source["security_coverage"][0]["missing_rows"] == 1



def test_industry_coverage_reports_missing_distribution_by_industry():
    from ashare_data.collection.industry import audit_industry_daily_coverage

    day = date(2026, 1, 5)
    bank = ("sw", "2026", "I1")
    computer = ("sw", "2026", "I2")
    report = audit_industry_daily_coverage(
        {"tqcenter": [{
            "classification_system": "sw", "classification_version": "2026",
            "industry_code": "I1", "trade_date": day,
        }]},
        expected_trade_dates=[day],
        industry_ranges={
            bank: (date(2020, 1, 1), None),
            computer: (date(2020, 1, 1), None),
        },
        calendar_baseline_complete=True,
    )
    source = report["sources"]["tqcenter"]
    assert source["missing_industry_count"] == 1
    assert source["fully_missing_industry_count"] == 1
    by_code = {item["industry_code"]: item for item in source["industry_coverage"]}
    assert by_code["I1"]["coverage_ratio"] == 1.0
    assert by_code["I2"]["coverage_ratio"] == 0.0



def test_daily_bar_coverage_can_emit_exact_missing_trade_dates_for_backfill():
    from ashare_data.market_data_reconciliation import audit_stock_daily_coverage

    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 8)]
    report = audit_stock_daily_coverage(
        {"tqcenter": [{"security_code": "600000.SH", "trade_date": days[0]}]},
        expected_trade_dates=days,
        security_ranges={"600000.SH": (date(2020, 1, 1), None)},
        calendar_baseline_complete=True,
        suspension_events_complete=True,
        include_missing_dates=True,
    )
    item = report["sources"]["tqcenter"]["security_coverage"][0]
    assert item["missing_rows"] == 2
    assert item["missing_trade_dates"] == ["2026-01-06", "2026-01-08"]


def test_industry_coverage_can_emit_exact_missing_trade_dates():
    from ashare_data.collection.industry import audit_industry_daily_coverage

    identity = ("sw", "2026", "I1")
    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 8)]
    report = audit_industry_daily_coverage(
        {"tqcenter": [{
            "classification_system": "sw", "classification_version": "2026",
            "industry_code": "I1", "trade_date": days[0],
        }]},
        expected_trade_dates=days,
        industry_ranges={identity: (date(2020, 1, 1), None)},
        calendar_baseline_complete=True,
        include_missing_dates=True,
    )
    item = report["sources"]["tqcenter"]["industry_coverage"][0]
    assert item["missing_rows"] == 2
    assert item["missing_trade_dates"] == ["2026-01-06", "2026-01-08"]
