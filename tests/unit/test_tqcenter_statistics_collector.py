from datetime import date
import pytest

from ashare_data.collection.market_statistics import TQCenterMarketStatisticsCollector
from ashare_data.collection.protocol import CollectionRequest


def test_statistics_collector_routes_market_request():
    class Client:
        def get_scjy_value(self, *args):
            assert args == (['SC3'], '20240101', '20240103')
            return {'SC3': [{'Date': '20240102', 'Value': ['12', '3']}]}

    request = CollectionRequest('tqcenter', 'market_statistics_raw', 'test',
        date(2024, 1, 1), date(2024, 1, 3), parameters={'scope': 'market', 'field_list': ['SC3']})
    rows = TQCenterMarketStatisticsCollector(Client()).collect(request)
    assert rows[0]['date'] == '2024-01-02'
    assert rows[0]['values'] == ['12', '3']


def test_statistics_collector_rejects_wrong_dataset():
    request = CollectionRequest('tqcenter', 'other', 'test')
    with pytest.raises(ValueError, match='does not match'):
        TQCenterMarketStatisticsCollector().collect(request)



def test_statistics_collector_uses_positional_sector_signature():
    class Client:
        def get_bkjy_value(self, *args):
            assert args == (
                ["880608.SH"], ["BK1"], "20240101", "20240131"
            )
            return {"880608.SH": {"BK1": [
                {"Date": "20240102", "Value": ["8", "9"]}
            ]}}

    request = CollectionRequest(
        "tqcenter", "market_statistics_raw", "sector-test",
        date(2024, 1, 1), date(2024, 1, 31),
        security_codes=("880608.SH",),
        parameters={"scope": "sector", "field_list": ["BK1"]},
    )
    rows = TQCenterMarketStatisticsCollector(Client()).collect(request)
    assert rows[0]["code"] == "880608.SH"
