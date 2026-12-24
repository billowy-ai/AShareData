from datetime import datetime, timezone
from decimal import Decimal
import pytest
from ashare_data.shareholder_market_activity import normalize_akshare_market_activity
NOW=datetime(2026,12,24,tzinfo=timezone.utc)
def test_holder_snapshot_report_period_and_announcement_are_distinct():
 r=normalize_akshare_market_activity([{"record_type":"top10_holder","security_code":"600000.SH","report_period":"20260930","announcement_date":"20261030","source_record_id":"holder1","source_payload":{"股东名称":"机构A","持股数量":"100000","持股比例":"1.25%"}}],collected_at=NOW)[0]
 assert r["report_period"].isoformat()=="2026-09-30"
 assert r["announcement_date"].isoformat()=="2026-10-30"
 assert r["holding_ratio"]==Decimal("0.0125") and r["shareholder_name"]=="机构A"
@pytest.mark.parametrize("kind",[ "restricted_release","block_trade"])
def test_event_activity_requires_effective_date(kind):
 with pytest.raises(ValueError,match="effective_date"):
  normalize_akshare_market_activity([{"record_type":kind,"security_code":"600000.SH","source_record_id":"x","source_payload":{}}],collected_at=NOW)
def test_unknown_payload_retained_and_duplicate_rejected():
 row={"record_type":"block_trade","security_code":"600000.SH","effective_date":"20261223","source_record_id":"b1","source_payload":{"未识别字段":"原样保留"}}
 assert "原样保留" in normalize_akshare_market_activity([row],collected_at=NOW)[0]["source_payload_json"]
 with pytest.raises(ValueError,match="duplicate"): normalize_akshare_market_activity([row,row],collected_at=NOW)
def test_future_announcement_and_invalid_ratios_rejected():
 with pytest.raises(ValueError,match="later than collected_at"):
  normalize_akshare_market_activity([{"record_type":"top10_holder","security_code":"600000.SH","report_period":"20260930","announcement_date":"20261225","source_record_id":"x","source_payload":{}}],collected_at=NOW)
 with pytest.raises(ValueError,match="holding_ratio"):
  normalize_akshare_market_activity([{"record_type":"top10_holder","security_code":"600000.SH","report_period":"20260930","source_record_id":"x","source_payload":{"持股比例":"150%"}}],collected_at=NOW)
