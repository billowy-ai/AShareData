from datetime import date
from decimal import Decimal

from scripts.export_qlib_csv import _factor_map, _qfq_factor, _symbol


def test_qlib_qfq_factor_multiplies_future_ex_date_factors():
    rows = [
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("0.5")},
        {"security_code":"600000.SH","ex_date":date(2026,3,1),"adjustment_factor":Decimal("0.8")},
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
