from datetime import date, datetime, timezone
from decimal import Decimal
import pytest
from ashare_data.corporate_actions import adjust_price, calculate_adjustment_factors, normalize_corporate_actions
NOW=datetime(2026,12,18,tzinfo=timezone.utc)
def action(**overrides):
 r={"security_code":"600000.SH","action_type":"cash_dividend","ex_date":"2026-06-01","announcement_date":"2026-05-01","record_date":"2026-05-29","pay_date":"2026-06-01","cash_dividend_per_share":"1.00","bonus_share_ratio":"0","transfer_share_ratio":"0","rights_issue_ratio":"0","rights_issue_price":None,"revision_id":"r1","source_record_id":"source-1"};r.update(overrides);return r
def test_normalize_action_preserves_announcement_and_ex_dates():
 rows=normalize_corporate_actions([action()],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
 assert rows[0]["announcement_date"]==date(2026,5,1) and rows[0]["ex_date"]==date(2026,6,1)
 assert rows[0]["cash_dividend_per_share"]==Decimal("1.00")
def test_action_normalizer_requires_revision_and_bounded_ex_date():
 with pytest.raises(ValueError,match="revision_id"): normalize_corporate_actions([action(revision_id="")],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
 with pytest.raises(ValueError,match="outside"): normalize_corporate_actions([action(ex_date="2025-12-31")],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
def test_calculate_cash_dividend_factor():
 rows=normalize_corporate_actions([action()],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
 factors=calculate_adjustment_factors(rows,previous_closes={("600000.SH",date(2026,6,1)):"10.00"})
 assert factors[0]["theoretical_ex_price"]==Decimal("9.00") and factors[0]["adjustment_factor"]==Decimal("10")/Decimal("9")
def test_combined_action_formula():
 rows=normalize_corporate_actions([action(action_type="combined",cash_dividend_per_share="0.5",bonus_share_ratio="0.1",transfer_share_ratio="0.1",rights_issue_ratio="0.2",rights_issue_price="5.0")],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
 factors=calculate_adjustment_factors(rows,previous_closes={("600000.SH",date(2026,6,1)):"10"})
 assert factors[0]["theoretical_ex_price"]==Decimal("10.5")/Decimal("1.4")
def test_adjustment_modes_are_point_in_time_anchored():
 f=[{"security_code":"600000.SH","ex_date":date(2026,6,1),"adjustment_factor":Decimal("10")/Decimal("9")}];pre=date(2026,5,29);post=date(2026,6,2)
 assert adjust_price("10","600000.SH",pre,f,mode="qfq",anchor_date=post)==Decimal("9")
 assert adjust_price("9","600000.SH",post,f,mode="qfq",anchor_date=post)==Decimal("9")
 assert adjust_price("9","600000.SH",post,f,mode="hfq",base_date=pre)==Decimal("10")
 assert adjust_price("10","600000.SH",pre,f,mode="dynamic",anchor_date=post)==Decimal("9")
def test_adjustment_requires_anchor_and_positive_close():
 with pytest.raises(ValueError,match="anchor_date"): adjust_price("10","600000.SH",date(2026,5,29),[],mode="dynamic")
 rows=normalize_corporate_actions([action()],source="fixture",collected_at=NOW,start_date=date(2026,1,1),end_date=date(2026,12,31))
 with pytest.raises(ValueError,match="positive previous close"): calculate_adjustment_factors(rows,previous_closes={})


def test_rights_issue_requires_subscription_price():
 with pytest.raises(ValueError, match="rights_issue_price"):
  normalize_corporate_actions([action(rights_issue_ratio="0.1", rights_issue_price=None)],
   source="fixture", collected_at=NOW, start_date=date(2026,1,1), end_date=date(2026,12,31))



def test_adjustment_factors_refuse_cross_source_double_counting():
    base = action(source_record_id="akshare:record")
    ak_rows = normalize_corporate_actions(
        [base], source="akshare", collected_at=NOW,
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
    )
    bs_rows = normalize_corporate_actions(
        [action(source_record_id="baostock:record")], source="baostock",
        collected_at=NOW, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
    )
    closes = {("600000.SH", date(2026, 6, 1)): "10"}
    with pytest.raises(ValueError, match="multiple corporate-action sources"):
        calculate_adjustment_factors(ak_rows + bs_rows, previous_closes=closes)
    factors = calculate_adjustment_factors(
        ak_rows + bs_rows, previous_closes=closes, source="akshare"
    )
    assert len(factors) == 1
    assert factors[0]["theoretical_ex_price"] == Decimal("9.00")



def test_adjustment_factor_uses_aggregate_share_bonus_ratio():
    rows = normalize_corporate_actions(
        [action(action_type="combined", cash_dividend_per_share="0.6",
                share_bonus_ratio="0.4", bonus_share_ratio=None,
                transfer_share_ratio=None, rights_issue_ratio=None)],
        source="tqcenter", collected_at=NOW,
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
    )
    factors = calculate_adjustment_factors(
        rows, previous_closes={("600000.SH", date(2026, 6, 1)): "10"}
    )
    assert factors[0]["theoretical_ex_price"] == Decimal("9.4") / Decimal("1.4")



def test_previous_close_loader_uses_preferred_dataset_and_rejects_close_conflicts(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from ashare_data.corporate_actions_mapping import load_previous_closes_from_parquet

    path = tmp_path / "preferred.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "security_code": "600000.SH",
        "trade_date": date(2026, 5, 29),
        "close": 10.25,
        "conflicts_json": "[]",
    }]), path)
    actions = [{"security_code": "600000.SH", "ex_date": date(2026, 6, 1)}]
    closes = load_previous_closes_from_parquet(
        tmp_path, actions, parquet_paths=[path], preferred_dataset=True,
    )
    assert closes[("600000.SH", date(2026, 6, 1))] == Decimal("10.25")

    pq.write_table(pa.Table.from_pylist([{
        "security_code": "600000.SH",
        "trade_date": date(2026, 5, 29),
        "close": 10.25,
        "conflicts_json": '[{"field":"close","selected_source":"tqcenter"}]',
    }]), path)
    with pytest.raises(ValueError, match="unresolved close conflicts"):
        load_previous_closes_from_parquet(
            tmp_path, actions, parquet_paths=[path], preferred_dataset=True,
        )



def test_adjustment_multiplier_rejects_duplicate_factors_for_same_ex_date():
    factors = [
        {"security_code": "600000.SH", "ex_date": date(2026, 6, 1), "adjustment_factor": "1.1"},
        {"security_code": "600000.SH", "ex_date": date(2026, 6, 1), "adjustment_factor": "1.1"},
    ]
    with pytest.raises(ValueError, match="duplicate adjustment factor"):
        adjust_price("10", "600000.SH", date(2026, 5, 29), factors,
                     mode="qfq", anchor_date=date(2026, 6, 2))


@pytest.mark.parametrize("value", ["0", "-1", "NaN", None])
def test_adjustment_multiplier_rejects_invalid_factor_values(value):
    factors = [{"security_code": "600000.SH", "ex_date": date(2026, 6, 1),
                "adjustment_factor": value}]
    with pytest.raises(ValueError, match="adjustment factor must be finite and positive"):
        adjust_price("10", "600000.SH", date(2026, 5, 29), factors,
                     mode="qfq", anchor_date=date(2026, 6, 2))


def test_adjustment_multiplier_rejects_future_anchor_before_bar_date():
    with pytest.raises(ValueError, match="anchor_date cannot be earlier"):
        adjust_price("10", "600000.SH", date(2026, 6, 2), [],
                     mode="dynamic", anchor_date=date(2026, 6, 1))


def test_adjustment_multiplier_ignores_other_security_duplicate_dates():
    factors = [
        {"security_code": "600000.SH", "ex_date": date(2026, 6, 1), "adjustment_factor": "1.1"},
        {"security_code": "000001.SZ", "ex_date": date(2026, 6, 1), "adjustment_factor": "1.2"},
    ]
    assert adjust_price("10", "600000.SH", date(2026, 5, 29), factors,
                        mode="qfq", anchor_date=date(2026, 6, 2)) == Decimal("9.0909090909")



def test_hfq_base_date_cannot_be_later_than_bar_date():
    with pytest.raises(ValueError, match="base_date cannot be later"):
        adjust_price("10", "600000.SH", date(2026, 5, 29), [],
                     mode="hfq", base_date=date(2026, 6, 2))



def test_adjustment_factor_refuses_unknown_corporate_action_terms():
    rows = normalize_corporate_actions(
        [action(cash_dividend_per_share=None, bonus_share_ratio=None,
                transfer_share_ratio=None, share_bonus_ratio=None,
                rights_issue_ratio=None, rights_issue_price=None)],
        source="fixture", collected_at=NOW,
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
    )
    with pytest.raises(ValueError, match="terms are unknown"):
        calculate_adjustment_factors(
            rows, previous_closes={("600000.SH", date(2026, 6, 1)): "10"}
        )


def test_adjustment_factor_accepts_explicit_zero_cash_dividend():
    rows = normalize_corporate_actions(
        [action(cash_dividend_per_share="0", bonus_share_ratio=None,
                transfer_share_ratio=None, share_bonus_ratio=None,
                rights_issue_ratio=None, rights_issue_price=None)],
        source="fixture", collected_at=NOW,
        start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
    )
    factors = calculate_adjustment_factors(
        rows, previous_closes={("600000.SH", date(2026, 6, 1)): "10"}
    )
    assert factors[0]["adjustment_factor"] == Decimal("1")
