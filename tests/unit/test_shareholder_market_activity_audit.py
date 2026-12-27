from datetime import date
from ashare_data.shareholder_market_activity_audit import audit_shareholder_market_activity
def row(source,provider,qty):
 return {"activity_id":source,"activity_type":"top10_holder","security_code":"600000.SH",
 "source":source,"source_record_id":source,"upstream_provider":provider,
 "report_period":date(2026,9,30),"effective_date":None,"available_at":None,
 "shareholder_name":"机构A","shares_qty":qty,"holding_ratio":None,"price_amount":None,"amount":None,"change_type":None}
def test_expected_grid_is_explicit_and_missing_is_not_assumed_closed():
 r=audit_shareholder_market_activity([row("akshare","eastmoney",100)],
 expected_security_codes=["600000.SH","000001.SZ"],expected_activity_types=["top10_holder"],
 expected_dates=[date(2026,9,30)])
 assert r["coverage_ratio"]==0.5 and not r["coverage_complete"] and r["coverage_claimed"] is False
 assert len(r["missing_expected_keys"])==1
def test_same_upstream_is_not_independent_cross_validation():
 r=audit_shareholder_market_activity([row("akshare","eastmoney",100),row("other_adapter","eastmoney",100)])
 assert len(r["non_independent_source_overlaps"])==1 and not r["cross_source_conflicts"]
def test_independent_source_conflict_is_reported_without_overwrite():
 r=audit_shareholder_market_activity([row("akshare","eastmoney",100),row("provider2","provider2",120)])
 assert len(r["cross_source_conflicts"])==1
def test_pit_missing_count_and_unknown_lineage_are_reported():
 x=row("unknown","",10);x.pop("upstream_provider")
 r=audit_shareholder_market_activity([x])
 assert r["pit_unavailable_rows"]==1 and r["sources_without_upstream_lineage"]==["unknown"]
