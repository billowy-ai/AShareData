from datetime import date
from types import SimpleNamespace
import pytest

from ashare_data.collection.industry import fetch_baostock_security_industry


class Result:
    error_code, error_msg = "0", "success"
    fields = ["updateDate", "code", "industry", "industryClassification"]
    def __init__(self, day, code, industry):
        self.rows = iter([[day, code, industry, "证监会行业分类"]])
    def next(self):
        self.row = next(self.rows, None)
        return self.row is not None
    def get_row_data(self):
        return self.row


class API:
    def __init__(self, industry="银行", override_date=None):
        self.industry, self.override_date, self.logged_out = industry, override_date, False
    def login(self):
        return SimpleNamespace(error_code="0", error_msg="success")
    def query_stock_industry(self, *, code, date):
        return Result(self.override_date or date, code, self.industry)
    def logout(self):
        self.logged_out = True


def test_historical_industry_preserves_provider_date_and_empty_classification():
    api = API(industry="")
    row = fetch_baostock_security_industry("600087.SH", date(2025, 12, 1), api=api)
    assert row["industry"] is None
    assert row["provider_date"] == date(2025, 12, 1)
    assert row["source_payload"]["code"] == "sh.600087"
    assert api.logged_out


def test_rejects_future_provider_date_and_logs_out():
    api = API(override_date="2026-01-01")
    with pytest.raises(ValueError, match="later"):
        fetch_baostock_security_industry("600000.SH", date(2025, 12, 1), api=api)
    assert api.logged_out
