from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from ashare_data.financial_audit import (
    audit_financial_facts,
    reconcile_financial_facts_as_of,
)


AS_OF = datetime(2026, 5, 1, tzinfo=timezone.utc)


def fact(source, value, *, available="2026-04-01T00:00:00+00:00",
         unit="CNY", currency="CNY", revision="r1", period=date(2025, 12, 31)):
    return {
        "security_code": "600000.SH",
        "report_period": period,
        "statement_type": "income",
        "metric_code": "net_profit",
        "metric_value": Decimal(str(value)) if value is not None else None,
        "unit": unit,
        "currency": currency,
        "announcement_date": date(2026, 3, 31),
        "available_at": datetime.fromisoformat(available),
        "revision_id": revision,
        "consolidation_scope": "consolidated",
        "source": source,
        "source_record_id": f"{source}:{revision}",
    }


def test_reconciliation_prefers_tqcenter_and_preserves_cross_source_conflict():
    rows = [
        fact("akshare", "110", revision="a1"),
        fact("baostock", "105", revision="b1"),
        fact("tqcenter", "100", revision="t1"),
    ]
    result = reconcile_financial_facts_as_of(rows, AS_OF)

    assert len(result) == 1
    selected = result[0]
    assert selected["source"] == "tqcenter"
    assert selected["metric_value"] == Decimal("100")
    assert selected["source_ids"] == ["akshare", "baostock", "tqcenter"]
    assert selected["reconciliation_status"] == "conflict"
    assert {item["source"] for item in selected["conflicts"]} == {"akshare", "baostock"}
    assert selected["selection_policy"].startswith("latest_per_source_then_tqcenter")


def test_reconciliation_supplements_null_preferred_value_from_akshare():
    rows = [fact("tqcenter", None), fact("akshare", "123")]
    result = reconcile_financial_facts_as_of(rows, AS_OF)

    assert result[0]["source"] == "akshare"
    assert result[0]["metric_value"] == Decimal("123")
    assert result[0]["reconciliation_status"] == "supplemented"
    assert result[0]["source_ids"] == ["akshare", "tqcenter"]


def test_reconciliation_uses_latest_revision_per_source_before_priority():
    rows = [
        fact("tqcenter", "100", available="2026-03-01T00:00:00+00:00", revision="old"),
        fact("tqcenter", "120", available="2026-04-01T00:00:00+00:00", revision="restated"),
        fact("akshare", "120", available="2026-04-10T00:00:00+00:00", revision="ak"),
    ]
    result = reconcile_financial_facts_as_of(rows, AS_OF)

    assert result[0]["source"] == "tqcenter"
    assert result[0]["revision_id"] == "restated"
    assert result[0]["reconciliation_status"] == "cross_checked"
    assert result[0]["conflicts"] == []


def test_reconciliation_excludes_facts_not_yet_available_at_cutoff():
    rows = [
        fact("tqcenter", "100", available="2026-03-01T00:00:00+00:00"),
        fact("tqcenter", "130", available="2026-06-01T00:00:00+00:00", revision="future"),
    ]
    result = reconcile_financial_facts_as_of(rows, AS_OF)

    assert result[0]["metric_value"] == Decimal("100")
    assert result[0]["revision_id"] == "r1"


def test_reconciliation_marks_unit_and_currency_mismatch_as_conflict():
    rows = [
        fact("tqcenter", "100", unit="CNY", currency="CNY"),
        fact("akshare", "100", unit="shares", currency="USD"),
    ]
    selected = reconcile_financial_facts_as_of(rows, AS_OF)[0]

    assert selected["reconciliation_status"] == "conflict"
    assert set(selected["conflicts"][0]["differences"]) == {
        "unit_mismatch", "currency_mismatch",
    }


def test_same_source_same_timestamp_conflicting_values_are_rejected():
    rows = [
        fact("tqcenter", "100", revision="a"),
        fact("tqcenter", "101", revision="b"),
    ]
    with pytest.raises(ValueError, match="ambiguous same-source"):
        reconcile_financial_facts_as_of(rows, AS_OF)


def test_reconciliation_is_input_order_independent():
    rows = [
        fact("baostock", "100", revision="b"),
        fact("akshare", "100", revision="a"),
        fact("tqcenter", "100", revision="t"),
    ]
    first = reconcile_financial_facts_as_of(rows, AS_OF)
    second = reconcile_financial_facts_as_of(list(reversed(rows)), AS_OF)

    assert first == second


def test_audit_reports_unknown_expected_security_and_conflict():
    rows = [
        fact("tqcenter", "100"),
        fact("akshare", "101"),
    ]
    report = audit_financial_facts(
        rows, expected_security_codes=["600000.SH", "000001.SZ"], as_of=AS_OF,
    )

    assert report["coverage_complete"] is False
    assert report["unobserved_expected_security_codes"] == ["000001.SZ"]
    assert report["cross_source_conflict_count"] == 1
    assert report["warning_count"] >= 2
    assert any(item["code"] == "no_financial_rows_for_expected_security" for item in report["issues"])


def test_audit_rejects_duplicate_fact_revision_and_invalid_pit_order():
    row = fact("tqcenter", "100")
    invalid = dict(row)
    invalid["available_at"] = datetime(2026, 3, 29, tzinfo=timezone.utc)
    report = audit_financial_facts([row, row, invalid], as_of=AS_OF)

    assert report["pit_violation_count"] == 1
    assert any(item["code"] == "duplicate_fact_revision" for item in report["issues"])
    assert any(item["code"] == "available_before_announcement" for item in report["issues"])


def test_reconciliation_rejects_naive_as_of_and_missing_required_provenance():
    with pytest.raises(ValueError, match="timezone-aware"):
        reconcile_financial_facts_as_of([], datetime(2026, 5, 1))
    row = fact("tqcenter", "100")
    row.pop("revision_id")
    with pytest.raises(ValueError, match="missing required fields"):
        reconcile_financial_facts_as_of([row], AS_OF)



def test_future_financial_rows_do_not_count_as_known_as_of_security_coverage():
    future = fact("tqcenter", "100", available="2026-06-01T00:00:00+00:00")
    report = audit_financial_facts(
        [future], expected_security_codes=["600000.SH"], as_of=AS_OF,
    )

    assert report["unobserved_expected_security_codes"] == ["600000.SH"]
    assert report["future_row_count_excluded_at_cutoff"] == 1
    assert report["selected_fact_count"] == 0
