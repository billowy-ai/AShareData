from datetime import date,datetime,timezone
from pathlib import Path
import pytest
from ashare_data.dataset_pipeline import build_dataset_table,publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
ROOT=Path(__file__).resolve().parents[2]
def test_generic_dataset_pipeline_publishes_calendar(tmp_path):
 validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
 rows=[{"market":"CN","trade_date":date(2026,1,2),"is_open":True,"source":"fixture","collected_at":datetime(2026,1,3,tzinfo=timezone.utc)}]
 table,report=build_dataset_table(rows,dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id="calendar-test",expected_start_date=date(2026,1,1),expected_end_date=date(2026,1,5))
 data=tmp_path/"data"; target=data/"normalized"/"trade_calendar"/"sample.parquet"
 with MetadataCatalog(tmp_path/"catalog.duckdb") as catalog:
  catalog.register_source_registry(load_source_registry(ROOT/"configs/sources/registry.yaml"))
  manifest,path=publish_dataset(table,dataset_name="trade_calendar",path=target,data_root=data,manifest_root=tmp_path/"manifests",catalog=catalog,source_id="baostock",run_id="calendar-test",dataset_version="1.0.0",schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="test",quality_report=report,min_date=date(2026,1,2),max_date=date(2026,1,2))
  assert path.exists() and target.exists()
  assert manifest.layer=="NORMALIZED" and manifest.row_count==1
  assert catalog.list_manifests("trade_calendar")[0]["manifest_id"]==manifest.manifest_id
def test_generic_pipeline_rejects_oversize_and_wrong_report(tmp_path):
 validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
 row={"market":"CN","trade_date":date(2026,1,2),"is_open":True,"source":"fixture","collected_at":datetime(2026,1,3,tzinfo=timezone.utc)}
 with pytest.raises(ValueError,match="max_rows"):
  build_dataset_table([row,row],dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id="calendar-test",max_rows=1)
 table,report=build_dataset_table([row],dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id="calendar-test")
 with pytest.raises(ValueError,match="does not match"):
  publish_dataset(table,dataset_name="trade_calendar",path=tmp_path/"x.parquet",data_root=tmp_path,manifest_root=tmp_path/"m",catalog=None,source_id=None,run_id="wrong",dataset_version="1",schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="test",quality_report=report)


def test_index_constituent_snapshot_schema_and_quality_pipeline(tmp_path):
 from decimal import Decimal
 validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
 rows=[{
  "index_code":"000300.SH","snapshot_date":date(2026,12,18),
  "source_update_date":date(2026,12,11),"security_code":"600000.SH",
  "security_name":"浦发银行","weight":Decimal("1.25"),
  "weight_unit":"provider_native","source":"baostock",
  "collected_at":datetime(2026,12,19,tzinfo=timezone.utc),
 }]
 table,report=build_dataset_table(rows,dataset_name="index_constituent_snapshots",
  registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,
  run_id="constituent-snapshot-test",expected_start_date=date(2026,12,18),
  expected_end_date=date(2026,12,18))
 assert report.passed and table.num_rows==1
 data=tmp_path/"data"; target=data/"normalized"/"index_constituent_snapshots"/"sample.parquet"
 with MetadataCatalog(tmp_path/"catalog.duckdb") as catalog:
  catalog.register_source_registry(load_source_registry(ROOT/"configs/sources/registry.yaml"))
  manifest,path=publish_dataset(table,dataset_name="index_constituent_snapshots",
   path=target,data_root=data,manifest_root=tmp_path/"manifests",catalog=catalog,
   source_id="baostock",run_id="constituent-snapshot-test",dataset_version="1.0.0",
   schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="test",
   quality_report=report,min_date=date(2026,12,18),max_date=date(2026,12,18))
  assert path.exists() and target.exists()
  assert manifest.layer=="NORMALIZED" and manifest.row_count==1


def test_publish_recovers_after_parquet_was_written_before_manifest(tmp_path):
 validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
 row={"market":"CN","trade_date":date(2026,1,2),"is_open":True,"source":"fixture","collected_at":datetime(2026,1,3,tzinfo=timezone.utc)}
 table,report=build_dataset_table([row],dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id="calendar-recovery")
 data=tmp_path/"data"; target=data/"normalized"/"trade_calendar"/"recovery.parquet"
 target.parent.mkdir(parents=True)
 from ashare_data.storage.parquet import write_parquet
 from ashare_data.quality import write_quality_report
 write_parquet(table,target)
 write_quality_report(report,data/"quality_reports")
 resumed_report=validator.validate_table("trade_calendar",table,run_id="calendar-recovery")
 with MetadataCatalog(tmp_path/"catalog.duckdb") as catalog:
  catalog.register_source_registry(load_source_registry(ROOT/"configs/sources/registry.yaml"))
  manifest,path=publish_dataset(table,dataset_name="trade_calendar",path=target,data_root=data,manifest_root=tmp_path/"manifests",catalog=catalog,source_id="baostock",run_id="calendar-recovery",dataset_version="1.0.0",schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="test",quality_report=resumed_report,min_date=date(2026,1,2),max_date=date(2026,1,2))
  assert target.exists() and path.exists()
  assert catalog.list_manifests("trade_calendar")[0]["manifest_id"]==manifest.manifest_id


def test_publish_refuses_conflicting_existing_parquet(tmp_path):
 validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
 rows=[{"market":"CN","trade_date":date(2026,1,2),"is_open":True,"source":"fixture","collected_at":datetime(2026,1,3,tzinfo=timezone.utc)}]
 table,report=build_dataset_table(rows,dataset_name="trade_calendar",registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,run_id="calendar-conflict")
 data=tmp_path/"data"; target=data/"normalized"/"trade_calendar"/"conflict.parquet"
 target.parent.mkdir(parents=True)
 from ashare_data.storage.parquet import write_parquet
 write_parquet(table.slice(0,0),target)
 with MetadataCatalog(tmp_path/"catalog.duckdb") as catalog:
  catalog.register_source_registry(load_source_registry(ROOT/"configs/sources/registry.yaml"))
  with pytest.raises(FileExistsError,match="conflicts"):
   publish_dataset(table,dataset_name="trade_calendar",path=target,data_root=data,manifest_root=tmp_path/"manifests",catalog=catalog,source_id="baostock",run_id="calendar-conflict",dataset_version="1.0.0",schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="test",quality_report=report)
