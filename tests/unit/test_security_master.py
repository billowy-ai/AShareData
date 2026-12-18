from datetime import datetime, timezone, date
import pytest
from ashare_data.security_master import security_code, optional_date, map_akshare_rows, map_tqcenter_record

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_codes():
    assert security_code("000001", "sz") == "000001.SZ"
    assert security_code("430047.BJ", "BJ") == "430047.BJ"
    for code, exchange in [("000001.SH", "SZ"), ("123", "SH"), ("600000", "XX")]:
        with pytest.raises(ValueError):
            security_code(code, exchange)


def test_dates():
    assert optional_date("20240102") == date(2024, 1, 2)
    assert optional_date("--") is None
    with pytest.raises(ValueError):
        optional_date("20240231")


def test_ak_sample():
    rows = map_akshare_rows([{"代码": "600000", "名称": "样本"}],
        exchange="SH", columns={"code": "代码", "name": "名称"},
        collected_at=NOW, status="listed")
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["list_date"] is None
    assert rows[0]["source"] == "akshare"


def test_limit():
    with pytest.raises(ValueError):
        map_akshare_rows([{"c": "600000"}] * 11, exchange="SH",
            columns={"code": "c"}, collected_at=NOW)


def test_tq_offline():
    row = map_tqcenter_record({"Code": "000001", "Name": "样本"},
        exchange="SZ", columns={"code": "Code", "name": "Name"}, collected_at=NOW)
    assert row["source"] == "tqcenter"
    assert row["list_status"] == "unknown"
    with pytest.raises(ValueError):
        map_tqcenter_record({"c": "000001"}, exchange="SZ",
            columns={"code": "c"}, collected_at=datetime(2026, 1, 1))
