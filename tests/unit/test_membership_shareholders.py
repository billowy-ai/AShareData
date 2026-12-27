from datetime import date,datetime,timezone
import pytest
from ashare_data.membership import normalize_index_constituents,normalize_industry_members,members_as_of
from ashare_data.shareholders import normalize_shareholder_events,shareholder_events_as_of
NOW=datetime(2026,12,19,tzinfo=timezone.utc)
def test_index_constituent_membership_is_pit():
 rows=normalize_index_constituents([
 {"index_code":"000300.SH","member_code":"600000.SH","valid_from":"2020-01-01","valid_to":"2022-01-01"},
 {"index_code":"000300.SH","member_code":"600000.SH","valid_from":"2022-01-01","valid_to":None}],source="fixture")
 assert members_as_of(rows,as_of=date(2021,1,1),group_field="index_code",group_value="000300.SH")==["600000.SH"]
 assert members_as_of(rows,as_of=date(2023,1,1),group_field="index_code",group_value="000300.SH")==["600000.SH"]
def test_membership_rejects_overlap_and_invalid_interval():
 with pytest.raises(ValueError,match="overlapping"):
  normalize_index_constituents([
   {"index_code":"000300.SH","member_code":"600000.SH","valid_from":"2020-01-01","valid_to":"2022-01-01"},
   {"index_code":"000300.SH","member_code":"600000.SH","valid_from":"2021-01-01","valid_to":None}],source="fixture")
 with pytest.raises(ValueError,match="later"):
  normalize_industry_members([{"classification_system":"SW","industry_code":"801010","member_code":"600000.SH","valid_from":"2022-01-01","valid_to":"2022-01-01"}],source="fixture")
def test_industry_membership_preserves_classification_version():
 rows=normalize_industry_members([{"classification_system":"SW","classification_version":"2021","industry_code":"801010","member_code":"600000.SH","valid_from":"2021-01-01"}],source="fixture")
 assert rows[0]["classification_version"]=="2021"
def test_shareholder_plan_is_not_collapsed_into_execution():
 rows=normalize_shareholder_events([{"event_id":"e1","security_code":"600000.SH","shareholder_name":"A","event_stage":"plan","direction":"decrease","announcement_date":"2026-01-01","plan_start_date":"2026-01-10","plan_end_date":"2026-03-01","shares_qty":"100000"}],source="fixture",collected_at=NOW)
 assert rows[0]["event_stage"]=="plan" and rows[0]["shares_qty"]==100000
 assert shareholder_events_as_of(rows,date(2025,12,31))==[]
 assert len(shareholder_events_as_of(rows,date(2026,1,2)))==1
def test_shareholder_events_validate_stage_direction_and_announcement():
 raw={"event_id":"e1","security_code":"600000.SH","shareholder_name":"A","event_stage":"filled","direction":"decrease","announcement_date":"2026-01-01"}
 with pytest.raises(ValueError,match="event_stage"): normalize_shareholder_events([raw],source="fixture",collected_at=NOW)
 raw["event_stage"]="plan";raw["announcement_date"]=None
 with pytest.raises(ValueError,match="announcement_date"): normalize_shareholder_events([raw],source="fixture",collected_at=NOW)



def test_tqcenter_gpjy_adapter_preserves_raw_value_components():
    from ashare_data.collection.shareholder_activity import fetch_tqcenter_gpjy_value

    calls=[]
    def fetch(**kwargs):
        calls.append(kwargs)
        return {
            "600000.SH": {
                "GP01": [{"Date":"20261218","Value":["123456"]}],
                "GP35": [{"Date":"20261218","Value":["1000","2000"]}],
            }
        }
    rows=fetch_tqcenter_gpjy_value(
        fetch,["600000.SH"],["GP01","GP35"],
        date(2026,12,1),date(2026,12,18),
    )
    assert len(rows)==2
    assert rows[0]["source_field"]=="GP01"
    assert rows[0]["raw_values"]==["123456"]
    assert rows[1]["raw_values"]==["1000","2000"]
    assert calls[0]["field_list"]==["GP01","GP35"]


def test_tqcenter_gpjy_adapter_rejects_missing_fields_and_out_of_range_dates():
    from ashare_data.collection.shareholder_activity import fetch_tqcenter_gpjy_value

    with pytest.raises(ValueError,match="omitted requested"):
        fetch_tqcenter_gpjy_value(
            lambda **_: {"600000.SH":{"GP01":[]}},
            ["600000.SH"],["GP01","GP35"],date(2026,12,1),date(2026,12,31),
        )
    with pytest.raises(ValueError,match="outside requested"):
        fetch_tqcenter_gpjy_value(
            lambda **_: {"600000.SH":{"GP01":[{"Date":"20270102","Value":["1"]}]}},
            ["600000.SH"],["GP01"],date(2026,12,1),date(2026,12,31),
        )



def test_gpjy_field_map_expands_components_and_keeps_zero():
 from datetime import datetime,timezone
 from decimal import Decimal
 from ashare_data.shareholder_mapping import map_tqcenter_gpjy_rows

 rows=map_tqcenter_gpjy_rows([{
  "security_code":"600000.SH","observation_date":"2026-12-18",
  "source_field":"GP35","raw_values":["0","2500"],
 }],field_map={
  "field_map_version":"test-v1",
  "fields":{"GP35":{"components":[
   {"value_index":0,"metric_code":"increase_shares","unit":"share","multiplier":"1"},
   {"value_index":1,"metric_code":"decrease_shares","unit":"share","multiplier":"1"},
  ]}},
 },collected_at=datetime(2026,12,19,tzinfo=timezone.utc))
 assert len(rows)==2
 by_metric={row["metric_code"]:row["metric_value"] for row in rows}
 assert by_metric["increase_shares"]==Decimal("0")
 assert by_metric["decrease_shares"]==Decimal("2500")
 assert rows[0]["available_at"]==datetime(2026,12,18,15,59,59,tzinfo=timezone.utc)


def test_gpjy_field_map_rejects_missing_component_value():
 from datetime import datetime,timezone
 from ashare_data.shareholder_mapping import map_tqcenter_gpjy_rows

 with pytest.raises(ValueError,match="missing component index"):
  map_tqcenter_gpjy_rows([{
   "security_code":"600000.SH","observation_date":"2026-12-18",
   "source_field":"GP35","raw_values":["1"],
  }],field_map={
   "field_map_version":"test-v1",
   "fields":{"GP35":{"components":[
    {"value_index":1,"metric_code":"decrease_shares","unit":"share","multiplier":"1"},
   ]}},
  },collected_at=datetime(2026,12,19,tzinfo=timezone.utc))



def test_shareholder_activity_table_schema_and_quality_validation():
 from pathlib import Path
 from datetime import datetime,timezone
 from ashare_data.shareholder_pipeline import build_shareholder_activity_table
 from ashare_data.quality.validator import QualityValidator

 root=Path(__file__).resolve().parents[2]
 raw=[{
  "security_code":"600000.SH","observation_date":"2026-12-18",
  "source_field":"GP01","raw_values":["123456"],
 }]
 field_map={
  "field_map_version":"test-v1",
  "fields":{"GP01":{"components":[
   {"value_index":0,"metric_code":"shareholder_count","unit":"count","multiplier":"1"},
  ]}},
 }
 validator=QualityValidator(
  root/"configs/schemas/registry.yaml",
  root/"configs/quality/rules.yaml",
 )
 table,report=build_shareholder_activity_table(
  raw,field_map=field_map,registry_path=root/"configs/schemas/registry.yaml",
  validator=validator,run_id="shareholder-activity-quality-test",
  collected_at=datetime(2026,12,19,tzinfo=timezone.utc),
 )
 assert table.num_rows==1
 assert report.passed is True



def test_shareholder_events_have_conservative_available_at_and_revision():
 from datetime import datetime,timezone
 rows=normalize_shareholder_events([{
  "event_id":"e2","security_code":"600000.SH","shareholder_name":"A",
  "event_stage":"completed","direction":"decrease",
  "announcement_date":"2026-12-18","shares_qty":"100",
 }],source="fixture",collected_at=NOW)
 assert rows[0]["available_at"]==datetime(2026,12,18,15,59,59,tzinfo=timezone.utc)
 assert rows[0]["revision_id"]
 assert shareholder_events_as_of(rows,datetime(2026,12,18,15,0,tzinfo=timezone.utc))==[]
 assert len(shareholder_events_as_of(rows,date(2026,12,18)))==1


def test_shareholder_events_reject_naive_available_at_and_invalid_batch_limit():
 raw={"event_id":"e3","security_code":"600000.SH","shareholder_name":"A",
      "event_stage":"plan","direction":"unknown","announcement_date":"2026-01-01",
      "available_at":datetime(2026,1,1)}
 with pytest.raises(ValueError,match="timezone-aware"):
  normalize_shareholder_events([raw],source="fixture",collected_at=NOW)
 with pytest.raises(ValueError,match="positive integer"):
  normalize_shareholder_events([],source="fixture",collected_at=NOW,max_rows=0)



def test_akshare_shareholder_count_table_passes_schema_quality():
 from pathlib import Path
 from datetime import datetime,timezone
 from ashare_data.shareholder_pipeline import build_akshare_shareholder_count_table
 from ashare_data.quality.validator import QualityValidator

 root=Path(__file__).resolve().parents[2]
 validator=QualityValidator(
  root/"configs/schemas/registry.yaml",
  root/"configs/quality/rules.yaml",
 )
 table,report=build_akshare_shareholder_count_table([{
  "security_code":"600000.SH","observation_date":"2026-09-30",
  "announcement_date":"2026-10-30","shareholder_count":"123456",
  "source_record_id":"akshare-gdhs:fixture",
 }],registry_path=root/"configs/schemas/registry.yaml",
 validator=validator,run_id="akshare-shareholder-quality-test",
 collected_at=datetime(2026,10,31,tzinfo=timezone.utc))
 assert table.num_rows==1
 assert report.passed is True



def test_akshare_shareholder_count_adapter_rejects_fractional_counts():
 from ashare_data.collection.shareholder_count import fetch_akshare_shareholder_count

 with pytest.raises(ValueError,match="non-negative integer"):
  fetch_akshare_shareholder_count(
   lambda _: [{
    "股东户数统计截止日":"2026-09-30",
    "股东户数-本次":"123.5",
    "股东户数公告日期":"2026-10-30",
   }],
   ["600000.SH"],date(2026,1,1),date(2026,12,31),
  )



def test_gpjy_field_map_rejects_placeholder_template_version():
 from ashare_data.shareholder_mapping import validate_gpjy_field_map

 with pytest.raises(ValueError,match="non-placeholder"):
  validate_gpjy_field_map({
   "field_map_version":"replace-with-reviewed-version",
   "fields":{"GP01":{"components":[
    {"value_index":0,"metric_code":"gp01_component_0","unit":"provider_native","multiplier":"1"},
   ]}},
  })



def test_shareholder_events_require_parent_evidence_and_preserve_pit():
 from datetime import datetime,timezone
 from pathlib import Path
 from ashare_data.shareholder_pipeline import build_shareholder_events_table
 from ashare_data.quality.validator import QualityValidator

 root=Path(__file__).resolve().parents[2]
 evidence={"cninfo":[{
  "security_code":"600000.SH","source_record_id":"holder-notice-01",
  "announcement_date":date(2026,12,18),"source_url":"https://example.org/holder.pdf",
 }]}
 approved=[{
  "source":"cninfo","security_code":"600000.SH",
  "source_record_id":"holder-notice-01","event_id":"event-01",
  "shareholder_name":"Example Holder","event_stage":"completed",
  "direction":"decrease","shares_qty":"1000",
  "announcement_date":"2026-12-18",
 }]
 table,report,bound=build_shareholder_events_table(
  approved,evidence_rows_by_source=evidence,
  registry_path=root/"configs/schemas/registry.yaml",
  validator=QualityValidator(root/"configs/schemas/registry.yaml",root/"configs/quality/rules.yaml"),
  run_id="shareholder-event-evidence-test",
  collected_at=datetime(2026,12,19,tzinfo=timezone.utc),
 )
 assert table.num_rows==1
 assert table.to_pylist()[0]["available_at"]==datetime(2026,12,18,15,59,59,tzinfo=timezone.utc)
 assert report.passed


def test_shareholder_event_publication_rejects_unmatched_source_record():
 from ashare_data.shareholder_pipeline import bind_shareholder_events_to_evidence
 with pytest.raises(ValueError,match="does not match parent evidence"):
  bind_shareholder_events_to_evidence([{
   "source":"cninfo","security_code":"600000.SH","source_record_id":"missing",
  }],{"cninfo":[{"security_code":"600000.SH","source_record_id":"other"}]})



def test_akshare_shareholder_activity_raw_collector_preserves_event_provenance():
    from types import SimpleNamespace
    from ashare_data.collection.akshare_shareholder_activity import fetch_akshare_shareholder_activity

    api=SimpleNamespace(
        stock_gdfx_free_holding_detail_em=lambda **kw:[{
            "股票代码":"600000","股票简称":"浦发银行","报告期":"2026-09-30",
            "公告日":"2026-10-25","股东名称":"示例股东","期末持股-数量":1000,
        }],
        stock_gdfx_holding_detail_em=lambda **kw:[],
        stock_restricted_release_detail_em=lambda **kw:[],
        stock_dzjy_mrmx=lambda **kw:[],
    )
    rows=fetch_akshare_shareholder_activity(
        api,event_types=["free_top10_holders"],report_dates=["20260930"],
    )
    assert rows[0]["security_code"]=="600000.SH"
    assert rows[0]["announcement_date"]=="2026-10-25"
    assert rows[0]["upstream_provider"]=="eastmoney"
    assert rows[0]["source_record_id"].startswith("akshare-activity:")



def test_chinaclear_pledge_collector_normalizes_codes_and_records_missing_weeks():
    from types import SimpleNamespace
    from ashare_data.collection.chinaclear_pledge import fetch_chinaclear_pledge_rows

    class InvalidParameterError(Exception): pass
    def fetch(date):
        if date=="20261204": raise InvalidParameterError("no weekly file")
        return [{
            "统计日期":"20261211","股票代码":"600000","股票简称":"浦发银行",
            "质押笔数":2.0,"无限售股份质押数量(万)":100.0,
            "有限售股份质押数量":20.0,"A股总股本":100000.0,"质押比例":0.12,
        }]
    rows=fetch_chinaclear_pledge_rows(
        SimpleNamespace(stock_gpzy_pledge_ratio_chinaclear=fetch),
        ["20261204","20261211"],
    )
    assert rows[0]["record_type"]=="query_status"
    assert rows[1]["security_code"]=="600000.SH"
    assert rows[1]["source_record_id"].startswith("chinaclear-pledge:")


def test_chinaclear_pledge_rejects_dates_before_source_coverage():
    from types import SimpleNamespace
    from ashare_data.collection.chinaclear_pledge import fetch_chinaclear_pledge_rows

    with pytest.raises(ValueError,match="starts on 2018-03-09"):
        fetch_chinaclear_pledge_rows(
            SimpleNamespace(stock_gpzy_pledge_ratio_chinaclear=lambda **kw:[]),
            ["20180302"],
        )



def test_chinaclear_pledge_normalizer_converts_units_and_blocks_pit_use():
    from datetime import datetime,timezone
    from decimal import Decimal
    from ashare_data.shareholder_pledge import normalize_chinaclear_pledge_rows

    rows=normalize_chinaclear_pledge_rows([{
        "record_type":"pledge_ratio","security_code":"600000.SH",
        "observation_date":"2026-12-11","source_record_id":"pledge-01",
        "source_payload":{
            "质押笔数":2.0,"无限售股份质押数量":100.0,
            "有限售股份质押数量(万)":20.0,"A股总股本(万)":100000.0,"质押比例(%)":12.5,
        },
    }],collected_at=datetime(2026,12,22,tzinfo=timezone.utc))
    assert rows[0]["free_pledged_shares"]==Decimal("1000000")
    assert rows[0]["restricted_pledged_shares"]==Decimal("200000")
    assert rows[0]["total_share_capital"]==Decimal("1000000000")
    assert rows[0]["pledge_ratio"]==Decimal("0.125")
    assert rows[0]["available_at"] is None
    assert rows[0]["pit_usable"] is False


def test_shareholder_events_as_of_date_uses_china_local_date_for_explicit_timestamp():
 from datetime import date,datetime,timezone
 from ashare_data.shareholders import normalize_shareholder_events,shareholder_events_as_of

 rows=normalize_shareholder_events([{
  "event_id":"late-cn-day","security_code":"600000.SH","shareholder_name":"A",
  "event_stage":"progress","direction":"decrease",
  "announcement_date":"2026-12-19",
  "available_at":datetime(2026,12,18,16,30,tzinfo=timezone.utc),
 }],source="fixture",collected_at=datetime(2026,12,20,tzinfo=timezone.utc))
 assert shareholder_events_as_of(rows,date(2026,12,18))==[]
 assert len(shareholder_events_as_of(rows,date(2026,12,19)))==1


def test_shareholder_events_reject_available_at_before_china_local_announcement_date():
 from datetime import datetime,timezone
 from ashare_data.shareholders import normalize_shareholder_events
 with pytest.raises(ValueError,match="cannot precede announcement_date"):
  normalize_shareholder_events([{
   "event_id":"too-early","security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"plan","direction":"unknown","announcement_date":"2026-12-19",
   "available_at":datetime(2026,12,18,15,0,tzinfo=timezone.utc),
  }],source="fixture",collected_at=datetime(2026,12,20,tzinfo=timezone.utc))



def test_shareholder_event_binding_rejects_conflicting_parent_document_evidence():
    from ashare_data.shareholder_pipeline import bind_shareholder_events_to_evidence

    evidence = {
        "akshare": [
            {
                "security_code": "600000.SH", "source_record_id": "holder-dup",
                "announcement_date": date(2026, 12, 18),
                "source_url": "https://example.org/holder",
                "document_sha256": "a" * 64,
            },
            {
                "security_code": "600000.SH", "source_record_id": "holder-dup",
                "announcement_date": date(2026, 12, 18),
                "source_url": "https://example.org/holder",
                "document_sha256": "b" * 64,
            },
        ]
    }
    with pytest.raises(ValueError, match="ambiguous"):
        bind_shareholder_events_to_evidence([{
            "source": "akshare", "security_code": "600000.SH",
            "source_record_id": "holder-dup", "event_id": "event-1",
            "event_stage": "plan", "direction": "decrease",
            "shareholder_name": "Example Holder",
            "announcement_date": date(2026, 12, 18),
        }], evidence)



def test_shareholder_event_lifecycle_reconstructs_only_explicitly_linked_stages():
 from ashare_data.shareholders import shareholder_event_lifecycle_as_of

 records=normalize_shareholder_events([
  {
   "event_id":"plan-1","parent_event_id":"plan-group-1",
   "security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"plan","direction":"unknown",
   "announcement_date":"2026-12-18","plan_start_date":"2026-12-20",
  },
  {
   "event_id":"done-1","parent_event_id":"plan-group-1",
   "security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"completed","direction":"decrease",
   "announcement_date":"2026-12-20","effective_date":"2026-12-20",
   "shares_qty":"1000",
  },
  {
   "event_id":"unlinked-plan","security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"plan","direction":"increase","announcement_date":"2026-12-19",
  },
 ],source="fixture",collected_at=datetime(2026,12,21,tzinfo=timezone.utc))
 early=shareholder_event_lifecycle_as_of(records,date(2026,12,19))
 assert {row["lifecycle_id"]:row["current_stage"] for row in early}=={
  "plan-group-1":"plan","unlinked-plan":"plan",
 }
 later=shareholder_event_lifecycle_as_of(records,date(2026,12,21))
 states={row["lifecycle_id"]:row["current_stage"] for row in later}
 assert states=={"plan-group-1":"completed","unlinked-plan":"plan"}
 assert next(row for row in later if row["lifecycle_id"]=="plan-group-1")["event_ids"]==["plan-1","done-1"]


def test_shareholder_event_lifecycle_rejects_same_time_conflicting_stage():
 from ashare_data.shareholders import shareholder_event_lifecycle_as_of

 rows=normalize_shareholder_events([
  {
   "event_id":"plan-a","parent_event_id":"same-plan",
   "security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"plan","direction":"decrease","announcement_date":"2026-12-18",
  },
  {
   "event_id":"cancel-b","parent_event_id":"same-plan",
   "security_code":"600000.SH","shareholder_name":"A",
   "event_stage":"cancelled","direction":"decrease","announcement_date":"2026-12-18",
  },
 ],source="fixture",collected_at=datetime(2026,12,19,tzinfo=timezone.utc))
 with pytest.raises(ValueError,match="ambiguous shareholder lifecycle state"):
  shareholder_event_lifecycle_as_of(rows,date(2026,12,19))



def test_index_membership_known_as_of_respects_announcement_availability():
 from datetime import datetime,timezone
 from ashare_data.membership import normalize_index_constituents,members_known_as_of,members_as_of

 rows=normalize_index_constituents([
  {
   "index_code":"000300.SH","member_code":"600000.SH",
   "valid_from":"2026-01-01","valid_to":None,
   "announcement_date":"2025-12-20",
  },
  {
   "index_code":"000300.SH","member_code":"000001.SZ",
   "valid_from":"2026-01-01","valid_to":None,
  },
 ],source="fixture")
 by_member={row["member_code"]:row for row in rows}
 assert by_member["600000.SH"]["pit_usable"] is True
 assert by_member["000001.SZ"]["pit_usable"] is False
 assert members_as_of(rows,as_of=date(2026,1,2),group_field="index_code",group_value="000300.SH")==["000001.SZ","600000.SH"]
 assert members_known_as_of(
  rows,as_of=date(2026,1,2),
  knowledge_cutoff=datetime(2025,12,20,15,59,58,tzinfo=timezone.utc),
  group_field="index_code",group_value="000300.SH",
 )==[]
 assert members_known_as_of(
  rows,as_of=date(2026,1,2),
  knowledge_cutoff=datetime(2025,12,20,16,0,tzinfo=timezone.utc),
  group_field="index_code",group_value="000300.SH",
 )==["600000.SH"]


def test_index_membership_rejects_available_at_before_announcement_and_naive_cutoff():
 from datetime import datetime,timezone
 from ashare_data.membership import normalize_index_constituents,members_known_as_of

 with pytest.raises(ValueError,match="cannot precede announcement_date"):
  normalize_index_constituents([{
   "index_code":"000300.SH","member_code":"600000.SH",
   "valid_from":"2026-01-01","announcement_date":"2025-12-20",
   "available_at":datetime(2025,12,19,15,0,tzinfo=timezone.utc),
  }],source="fixture")
 rows=normalize_index_constituents([{
  "index_code":"000300.SH","member_code":"600000.SH",
  "valid_from":"2026-01-01","announcement_date":"2025-12-20",
 }],source="fixture")
 with pytest.raises(ValueError,match="knowledge_cutoff"):
  members_known_as_of(rows,as_of=date(2026,1,2),knowledge_cutoff=datetime(2025,12,20),
   group_field="index_code",group_value="000300.SH")



def test_members_known_as_of_rejects_naive_and_pre_announcement_timestamps():
 from datetime import datetime,timezone
 from ashare_data.membership import members_known_as_of

 base={
  "index_code":"000300.SH","member_code":"600000.SH",
  "valid_from":date(2026,1,1),"valid_to":None,
  "pit_usable":True,"announcement_date":date(2025,12,20),
 }
 with pytest.raises(ValueError,match="timezone-aware"):
  members_known_as_of([{**base,"available_at":datetime(2025,12,20)}],
   as_of=date(2026,1,2),knowledge_cutoff=datetime(2025,12,21,tzinfo=timezone.utc),
   group_field="index_code",group_value="000300.SH")
 with pytest.raises(ValueError,match="cannot precede announcement_date"):
  members_known_as_of([{**base,"available_at":datetime(2025,12,19,15,0,tzinfo=timezone.utc)}],
   as_of=date(2026,1,2),knowledge_cutoff=datetime(2025,12,21,tzinfo=timezone.utc),
   group_field="index_code",group_value="000300.SH")
