from datetime import datetime, timezone
from decimal import Decimal
import pytest
from ashare_data.shareholder_market_activity import normalize_akshare_market_activity
NOW=datetime(2026,12,24,tzinfo=timezone.utc)
def test_holder_period_is_not_effective_date_and_pit_is_announcement_based():
 r=normalize_akshare_market_activity([{"record_type":"top10_holder","security_code":"600000.SH","report_period":"20260930","announcement_date":"20261030","source_record_id":"h1","source_payload":{"股东名称":"机构A","持股数量(股)":"100000","持股比例":"1.25%"}}],collected_at=NOW)[0]
 assert r["report_period"].isoformat()=="2026-09-30" and r["effective_date"] is None
 assert r["available_at"]==datetime(2026,10,30,15,59,59,tzinfo=timezone.utc)
 assert r["holding_ratio"]==Decimal("0.0125") and r["shares_unit"]=="share"
def test_trade_and_unlock_require_effective_date():
 for kind in ("restricted_release","block_trade"):
  with pytest.raises(ValueError,match="effective_date"):
   normalize_akshare_market_activity([{"record_type":kind,"security_code":"600000.SH","source_record_id":"x","source_payload":{}}],collected_at=NOW)
def test_payload_retained_and_duplicate_identity_rejected():
 row={"record_type":"block_trade","security_code":"600000.SH","effective_date":"20261223","source_record_id":"b1","source_payload":{"未知字段":"原样保留"}}
 result=normalize_akshare_market_activity([row],collected_at=NOW)[0]
 assert "原样保留" in result["source_payload_json"] and result["upstream_provider"]=="eastmoney"
 with pytest.raises(ValueError,match="duplicate"):normalize_akshare_market_activity([row,row],collected_at=NOW)
def test_future_announcement_and_invalid_ratio_rejected():
 row={"record_type":"top10_holder","security_code":"600000.SH","report_period":"20260930","announcement_date":"20261225","source_record_id":"h1","source_payload":{}}
 with pytest.raises(ValueError,match="later than collected_at"):normalize_akshare_market_activity([row],collected_at=NOW)
 row["announcement_date"]=None;row["source_payload"]={"持股比例":"150%"}
 with pytest.raises(ValueError,match="holding_ratio"):normalize_akshare_market_activity([row],collected_at=NOW)
