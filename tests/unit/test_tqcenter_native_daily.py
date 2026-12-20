from datetime import date

import pandas as pd

from ashare_data.collection import tqcenter_client
from ashare_data.collection.daily_bars import fetch_tqcenter_daily_bars
from ashare_data.collection.index_daily import fetch_tqcenter_index_daily_bars


def test_native_stock_bars_preserve_provider_factor(monkeypatch):
    class Client:
        def get_market_data(self, **kwargs):
            assert kwargs['dividend_type'] == 'none'
            assert kwargs['fill_data'] is False
            return {field: pd.DataFrame({'600000.SH': [value]}, index=['20240102'])
                    for field, value in {'Open': 10, 'High': 11, 'Low': 9, 'Close': 10,
                        'Volume': 100, 'Amount': 0.1, 'ForwardFactor': 0.8,
                        'VolInStock': 0}.items()}

    monkeypatch.setattr(tqcenter_client, 'get_tqcenter_client', lambda path: Client())
    rows = fetch_tqcenter_daily_bars('600000.SH', date(2024, 1, 2), date(2024, 1, 2))
    assert rows[0]['source_forward_factor'] == 0.8
    assert rows[0]['source_vol_in_stock'] == 0
    index_rows = fetch_tqcenter_index_daily_bars('600000.SH', date(2024, 1, 2), date(2024, 1, 2))
    assert 'source_forward_factor' not in index_rows[0]
