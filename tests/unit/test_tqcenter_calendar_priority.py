from datetime import date, datetime, timezone
from ashare_data.calendar import reconcile_market_trade_calendar


def test_tqcenter_open_dates_and_baostock_closed_dates():
    rows, warnings = reconcile_market_trade_calendar({
        'tqcenter': [{'calendar_date': '2024-01-05', 'is_trading_day': '1'}],
        'baostock': [{'calendar_date': '2024-01-05', 'is_trading_day': '1'},
                     {'calendar_date': '2024-01-06', 'is_trading_day': '0'}],
    }, market='CN', collected_at=datetime.now(timezone.utc), start_date=date(2024, 1, 5),
       end_date=date(2024, 1, 6), primary_source='tqcenter')
    assert [r['is_open'] for r in rows] == [True, False]
    assert warnings == []


def test_missing_primary_open_date_is_reported():
    rows, warnings = reconcile_market_trade_calendar({
        'tqcenter': [{'calendar_date': '2024-01-05', 'is_trading_day': '1'}],
        'baostock': [{'calendar_date': '2024-01-06', 'is_trading_day': '1'}],
    }, market='CN', collected_at=datetime.now(timezone.utc), start_date=date(2024, 1, 5),
       end_date=date(2024, 1, 6), primary_source='tqcenter')
    assert len(rows) == 2
    assert warnings[0]['warning'] == 'primary_open_date_missing'
