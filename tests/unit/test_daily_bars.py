from datetime import date
import pytest
from ashare_data.collection.daily_bars import DailyBarsCollector, _validated_scope

def test_daily_bars_collector_normalizes_one_symbol_and_units():
    calls=[]
    def fetch(code,start,end):
        calls.append((code,start,end))
        return [{"d":"2026-12-14","o":"10","h":"11","l":"9","c":"10.5","v":"12","a":"123.45"}]
    collector=DailyBarsCollector("akshare",fetch,
        columns={"trade_date":"d","open":"o","high":"h","low":"l","close":"c","volume":"v","turnover":"a"},
        volume_unit="lot",turnover_unit="10k_CNY")
    request=type("Request",(),{"source_id":"akshare","dataset_name":"stock_daily",
        "security_codes":("600000.SH",),"start_date":date(2026,12,10),"end_date":date(2026,12,18)})()
    rows=collector.collect(request)
    assert len(calls)==1 and calls[0][0]=="600000.SH"
    assert rows[0]["security_code"]=="600000.SH"
    assert rows[0]["volume"]==1200 and rows[0]["turnover"]==1234500
    assert rows[0]["close"]==10.5

def test_daily_bars_collector_rejects_multi_symbol_and_overwide_ranges():
    collector=DailyBarsCollector("baostock",lambda *_:[],
        columns={"trade_date":"date"},volume_unit="share",turnover_unit="CNY")
    request=type("Request",(),{"source_id":"baostock","dataset_name":"stock_daily",
        "security_codes":("600000.SH","000001.SZ"),"start_date":date(2026,12,10),
        "end_date":date(2026,12,18)})()
    with pytest.raises(ValueError,match="exactly one"): collector.collect(request)
    with pytest.raises(ValueError,match="10 calendar days"):
        _validated_scope("600000.SH",date(2026,12,1),date(2026,12,11))

def test_daily_bars_collector_rejects_wrong_dataset_and_out_of_range_rows():
    collector=DailyBarsCollector("baostock",lambda *_:[{"date":"2026-12-20","open":10,"high":11,
        "low":9,"close":10,"volume":1,"amount":1}],
        columns={"trade_date":"date","open":"open","high":"high","low":"low",
                 "close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share",turnover_unit="CNY")
    request=type("Request",(),{"source_id":"baostock","dataset_name":"stock_daily",
        "security_codes":("600000.SH",),"start_date":date(2026,12,10),
        "end_date":date(2026,12,18)})()
    with pytest.raises(ValueError,match="outside"): collector.collect(request)
