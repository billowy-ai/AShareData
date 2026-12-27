from datetime import date,datetime,timezone
from decimal import Decimal
import pytest
from ashare_data.security_events import normalize_security_events,risk_warning_state_as_of,security_events_known_as_of
from ashare_data.financial import normalize_financial_facts,financial_facts_as_of
NOW=datetime(2026,12,18,tzinfo=timezone.utc)
def test_risk_events_preserve_announcement_and_effective_dates():
 rows=normalize_security_events([{"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"ST","announcement_date":"2026-03-01","effective_date":"2026-03-05","revision_id":"r1"}],source="fixture",collected_at=NOW)
 assert rows[0]["announcement_date"]==date(2026,3,1) and rows[0]["effective_date"]==date(2026,3,5)
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,3,3)) is None
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,3,6))=="ST"
def test_risk_warning_change_and_removal_are_pit():
 rows=normalize_security_events([
 {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"ST","announcement_date":"2026-01-01","effective_date":"2026-01-02","revision_id":"1"},
 {"security_code":"600000.SH","event_type":"risk_warning_changed","event_subtype":"*ST","announcement_date":"2026-02-01","effective_date":"2026-02-02","revision_id":"2"},
 {"security_code":"600000.SH","event_type":"risk_warning_removed","announcement_date":"2026-03-01","effective_date":"2026-03-02","revision_id":"3"}],source="fixture",collected_at=NOW)
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,2,3))=="*ST"
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,3,3))=="none"
 assert len(security_events_known_as_of(rows,date(2026,1,15)))==1
def test_security_event_requires_pit_announcement_and_revision():
 with pytest.raises(ValueError,match="announcement_date"):
  normalize_security_events([{"security_code":"600000.SH","event_type":"other","revision_id":"r"}],source="fixture",collected_at=NOW)
def fact(revision,available,value):
 return {"security_code":"600000.SH","report_period":"2025-12-31","statement_type":"income","metric_code":"net_profit","metric_value":value,"unit":"CNY","announcement_date":available.date().isoformat(),"available_at":available,"revision_id":revision}
def test_financial_facts_keep_revisions_and_select_as_of():
 r1=datetime(2026,3,1,tzinfo=timezone.utc);r2=datetime(2026,4,1,tzinfo=timezone.utc)
 rows=normalize_financial_facts([fact("r1",r1,"100"),fact("r2",r2,"120")],source="fixture",collected_at=NOW,start_period=date(2025,1,1),end_period=date(2025,12,31))
 assert len(rows)==2 and rows[0]["metric_value"]==Decimal("100")
 assert financial_facts_as_of(rows,datetime(2026,3,15,tzinfo=timezone.utc))[0]["revision_id"]=="r1"
 assert financial_facts_as_of(rows,datetime(2026,4,2,tzinfo=timezone.utc))[0]["metric_value"]==Decimal("120")
def test_financial_fact_requires_available_timestamp_and_period_bound():
 with pytest.raises(ValueError,match="available_at"):
  normalize_financial_facts([{"security_code":"600000.SH","report_period":"2025-12-31","statement_type":"income","metric_code":"x","announcement_date":"2025-12-31","revision_id":"r1"}],source="fixture",collected_at=NOW,start_period=date(2025,1,1),end_period=date(2025,12,31))
 with pytest.raises(ValueError,match="outside"):
  normalize_financial_facts([fact("r1",NOW,"1")],source="fixture",collected_at=NOW,start_period=date(2024,1,1),end_period=date(2024,12,31))



def test_security_event_approval_binds_to_parent_cninfo_announcement():
 from ashare_data.security_events_pipeline import bind_security_events_to_announcements
 from ashare_data.security_events import normalize_security_events

 announced=datetime(2026,12,18,8,30,tzinfo=timezone.utc)
 parent=[{
  "security_code":"600000.SH","source_record_id":"ann-001",
  "announcement_date":date(2026,12,18),"announced_at":announced,
  "source_url":"https://www.cninfo.com.cn/notice/ann-001",
 }]
 approved=bind_security_events_to_announcements([{
  "security_code":"600000.SH","source_record_id":"ann-001",
  "event_type":"risk_warning_applied","event_subtype":"ST",
  "effective_date":"2026-12-21","revision_id":"review-v1",
 }],parent)
 rows=normalize_security_events(
  approved,source="cninfo",collected_at=NOW,
 )
 assert rows[0]["announcement_date"]==date(2026,12,18)
 assert rows[0]["announced_at"]==announced
 assert rows[0]["effective_date"]==date(2026,12,21)
 assert rows[0]["source_url"]==parent[0]["source_url"]


def test_security_event_approval_rejects_unknown_or_mismatched_announcement():
 from ashare_data.security_events_pipeline import bind_security_events_to_announcements

 parent=[{
  "security_code":"600000.SH","source_record_id":"ann-001",
  "announcement_date":date(2026,12,18),
  "announced_at":datetime(2026,12,18,8,30,tzinfo=timezone.utc),
  "source_url":"https://www.cninfo.com.cn/notice/ann-001",
 }]
 with pytest.raises(ValueError,match="not found"):
  bind_security_events_to_announcements([{
   "security_code":"600000.SH","source_record_id":"missing",
   "event_type":"risk_warning_applied","revision_id":"r1",
  }],parent)
 with pytest.raises(ValueError,match="security_code"):
  bind_security_events_to_announcements([{
   "security_code":"000001.SZ","source_record_id":"ann-001",
   "event_type":"risk_warning_applied","revision_id":"r1",
  }],parent)



def test_security_event_table_passes_schema_and_quality_validation():
 from pathlib import Path
 from ashare_data.security_events_pipeline import build_security_events_table
 from ashare_data.quality.validator import QualityValidator

 root=Path(__file__).resolve().parents[2]
 announcement=[{
  "security_code":"600000.SH","source_record_id":"ann-002",
  "announcement_date":date(2026,12,18),
  "announced_at":datetime(2026,12,18,8,30,tzinfo=timezone.utc),
  "source_url":"https://www.cninfo.com.cn/notice/ann-002",
 }]
 approved=[{
  "security_code":"600000.SH","source_record_id":"ann-002",
  "event_type":"risk_warning_applied","event_subtype":"ST",
  "effective_date":"2026-12-21","revision_id":"review-v2",
 }]
 validator=QualityValidator(
  root/"configs/schemas/registry.yaml",
  root/"configs/quality/rules.yaml",
 )
 table,report=build_security_events_table(
  approved,announcement_rows=announcement,
  registry_path=root/"configs/schemas/registry.yaml",
  validator=validator,run_id="security-events-quality-test",
 )
 assert table.num_rows==1
 assert report.passed is True



def test_security_event_timestamp_visibility_uses_china_market_date():
    announced_at = datetime(2026, 12, 18, 16, 30, tzinfo=timezone.utc)
    rows = normalize_security_events([{
        "security_code": "600000.SH",
        "event_type": "risk_warning_applied",
        "event_subtype": "ST",
        "announced_at": announced_at,
        "effective_date": "2026-12-20",
        "revision_id": "late-utc-announcement",
    }], source="fixture", collected_at=NOW)
    assert security_events_known_as_of(rows, date(2026, 12, 18)) == []
    assert len(security_events_known_as_of(rows, date(2026, 12, 19))) == 1


def test_security_event_as_of_rejects_datetime_and_invalid_announcement_timestamp():
    rows = normalize_security_events([{
        "security_code": "600000.SH",
        "event_type": "other",
        "announcement_date": "2026-12-18",
        "revision_id": "r1",
    }], source="fixture", collected_at=NOW)
    with pytest.raises(TypeError, match="datetime.date"):
        security_events_known_as_of(rows, datetime(2026, 12, 18, tzinfo=timezone.utc))



def test_security_event_announcement_date_must_match_announced_at_china_date():
    with pytest.raises(ValueError, match="conflicts with announced_at"):
        normalize_security_events([{
            "security_code": "600000.SH",
            "event_type": "other",
            "announcement_date": "2026-12-18",
            "announced_at": datetime(2026, 12, 18, 16, 30, tzinfo=timezone.utc),
            "revision_id": "mismatch",
        }], source="fixture", collected_at=NOW)


def test_risk_warning_state_rejects_conflicting_events_with_same_effective_and_announcement_date():
    rows = normalize_security_events([
        {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"ST",
         "announcement_date":"2026-12-18","effective_date":"2026-12-21","revision_id":"st"},
        {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"*ST",
         "announcement_date":"2026-12-18","effective_date":"2026-12-21","revision_id":"star-st"},
    ], source="fixture", collected_at=NOW)
    with pytest.raises(ValueError, match="ambiguous risk-warning events"):
        risk_warning_state_as_of(rows, "600000.SH", date(2026,12,22))



def test_financial_fact_requires_announcement_date_for_pit_visibility():
    row = fact("missing-announcement", NOW, "10")
    row.pop("announcement_date")
    with pytest.raises(ValueError, match="announcement_date"):
        normalize_financial_facts(
            [row], source="fixture", collected_at=NOW,
            start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
        )


def test_financial_fact_rejects_available_at_before_china_announcement_date():
    row = fact(
        "early-availability",
        datetime(2026, 3, 1, 15, 0, tzinfo=timezone.utc),
        "10",
    )
    row["announcement_date"] = "2026-03-02"
    with pytest.raises(ValueError, match="cannot precede announcement_date"):
        normalize_financial_facts(
            [row], source="fixture", collected_at=NOW,
            start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
        )


def test_financial_as_of_rejects_ambiguous_same_timestamp_revisions():
    available = datetime(2026, 3, 1, tzinfo=timezone.utc)
    rows = normalize_financial_facts(
        [fact("revision-a", available, "10"), fact("revision-b", available, "11")],
        source="fixture", collected_at=NOW,
        start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
    )
    with pytest.raises(ValueError, match="ambiguous financial revisions"):
        financial_facts_as_of(rows, datetime(2026, 3, 2, tzinfo=timezone.utc))



def test_financial_as_of_rejects_same_timestamp_value_with_conflicting_units():
    available = datetime(2026, 3, 1, tzinfo=timezone.utc)
    first = fact("revision-a", available, "10")
    second = fact("revision-b", available, "10")
    second["unit"] = "shares"
    rows = normalize_financial_facts(
        [first, second], source="fixture", collected_at=NOW,
        start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
    )
    with pytest.raises(ValueError, match="ambiguous financial revisions"):
        financial_facts_as_of(rows, datetime(2026, 3, 2, tzinfo=timezone.utc))



def test_financial_as_of_selects_equal_semantic_provenance_deterministically():
    available = datetime(2026, 3, 1, tzinfo=timezone.utc)
    first = fact("revision-z", available, "10")
    second = fact("revision-a", available, "10")
    forward = normalize_financial_facts(
        [first, second], source="fixture", collected_at=NOW,
        start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
    )
    reverse = normalize_financial_facts(
        [second, first], source="fixture", collected_at=NOW,
        start_period=date(2025, 1, 1), end_period=date(2025, 12, 31),
    )
    cutoff = datetime(2026, 3, 2, tzinfo=timezone.utc)
    assert financial_facts_as_of(forward, cutoff)[0]["revision_id"] == "revision-a"
    assert financial_facts_as_of(reverse, cutoff)[0]["revision_id"] == "revision-a"



def test_risk_warning_state_respects_explicit_end_date():
 rows=normalize_security_events([
  {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"ST",
   "announcement_date":"2026-01-01","effective_date":"2026-01-02","end_date":"2026-02-01","revision_id":"bounded"},
 ],source="fixture",collected_at=NOW)
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,1,15))=="ST"
 assert risk_warning_state_as_of(rows,"600000.SH",date(2026,2,1)) is None


def test_risk_warning_state_does_not_resolve_different_same_effective_date_events_by_announcement_order():
 rows=normalize_security_events([
  {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"ST",
   "announcement_date":"2026-01-01","effective_date":"2026-02-01","revision_id":"early"},
  {"security_code":"600000.SH","event_type":"risk_warning_applied","event_subtype":"*ST",
   "announcement_date":"2026-01-15","effective_date":"2026-02-01","revision_id":"later"},
 ],source="fixture",collected_at=NOW)
 with pytest.raises(ValueError,match="ambiguous risk-warning events"):
  risk_warning_state_as_of(rows,"600000.SH",date(2026,2,2))
