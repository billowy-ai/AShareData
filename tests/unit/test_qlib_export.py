from datetime import date
from decimal import Decimal

from scripts.export_qlib_csv import _factor_map, _qfq_factor, _symbol


def test_qlib_qfq_factor_multiplies_future_ex_date_factors():
    rows = [
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("2")},
        {"security_code":"600000.SH","ex_date":date(2026,3,1),"adjustment_factor":Decimal("1.25")},
    ]
    factors = _factor_map(rows,date(2026,1,1),date(2026,3,31))
    assert _qfq_factor("600000.SH",date(2026,1,1),factors)==Decimal("0.40")
    assert _qfq_factor("600000.SH",date(2026,2,15),factors)==Decimal("0.8")
    assert _qfq_factor("600000.SH",date(2026,3,1),factors)==Decimal("1")


def test_qlib_export_symbol_uses_qlib_exchange_prefix():
    assert _symbol("600000.SH")=="SH600000"
    assert _symbol("000001.SZ")=="SZ000001"
    assert _symbol("430047.BJ")=="BJ430047"



def test_qlib_export_factor_ignores_actions_on_or_before_bar_date():
    rows = [
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("0.5")},
    ]
    factors = _factor_map(rows,date(2026,1,1),date(2026,3,1))
    assert _qfq_factor("600000.SH",date(2026,2,1),factors)==Decimal("1")



def test_qlib_qfq_prices_and_volume_are_adjusted_consistently():
    from scripts.export_qlib_csv import _qlib_factor, _adjusted_value

    events = _factor_map([
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("1.1111111111111111")},
    ],date(2026,1,1),date(2026,3,1))
    factor = _qlib_factor("600000.SH",date(2026,1,1),date(2026,1,1),events)
    assert factor == Decimal("1")
    later = _qlib_factor("600000.SH",date(2026,2,2),date(2026,1,1),events)
    assert later > Decimal("1")
    assert _adjusted_value(10,later) == Decimal("10") * later
    assert _adjusted_value(1000,later,divide=True) == Decimal("1000") / later



def test_qlib_export_only_blocks_conflicts_inside_selected_date_range():
    from scripts.export_qlib_csv import _select_export_rows

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2025, 12, 31),
         "reconciliation_status": "conflict"},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5),
         "reconciliation_status": "preferred"},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 6),
         "reconciliation_status": "preferred"},
    ]
    selected, start, end, conflicts = _select_export_rows(
        rows, date(2026, 1, 1), date(2026, 1, 31),
    )
    assert len(selected) == 2
    assert start == date(2026, 1, 1)
    assert end == date(2026, 1, 31)
    assert conflicts == 0


def test_qlib_export_rejects_conflict_inside_selected_date_range():
    import pytest
    from scripts.export_qlib_csv import _select_export_rows

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5),
         "reconciliation_status": "conflict"},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 6),
         "reconciliation_status": "preferred"},
    ]
    with pytest.raises(ValueError, match="inside the requested export range"):
        _select_export_rows(rows, date(2026, 1, 1), date(2026, 1, 31))


def test_qlib_export_allows_selected_conflicts_only_with_explicit_override():
    from scripts.export_qlib_csv import _select_export_rows

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5),
         "reconciliation_status": "conflict"},
    ]
    selected, _, _, conflicts = _select_export_rows(
        rows, date(2026, 1, 1), date(2026, 1, 31), allow_conflicts=True,
    )
    assert len(selected) == 1
    assert conflicts == 1
