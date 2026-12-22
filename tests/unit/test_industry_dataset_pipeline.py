from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.dataset_pipeline import build_dataset_table
from ashare_data.quality.validator import QualityValidator

ROOT = Path(__file__).resolve().parents[2]


def test_industry_datasets_pass_registered_schema_and_quality_rules():
    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
    )
    collected = datetime(2026, 12, 11, tzinfo=timezone.utc)
    master, master_report = build_dataset_table(
        [{
            "classification_system": "eastmoney_industry",
            "classification_version": "provider_current",
            "industry_code": "BK0475", "industry_name": "银行",
            "parent_code": None, "level": None, "source": "akshare",
            "collected_at": collected,
        }],
        dataset_name="industry_master",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-master-schema",
    )
    daily, daily_report = build_dataset_table(
        [{
            "classification_system": "eastmoney_industry",
            "classification_version": "provider_current",
            "industry_code": "BK0475", "trade_date": date(2026, 12, 2),
            "open": 10.0, "high": 11.0, "low": 9.0,
            "close": 10.5, "volume": 1200,
            "turnover": 345000.0, "source": "akshare",
            "collected_at": collected,
        }],
        dataset_name="industry_daily",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-daily-schema",
        expected_start_date=date(2026, 12, 1), expected_end_date=date(2026, 12, 10),
    )
    assert master.num_rows == daily.num_rows == 1
    assert master_report.passed and daily_report.passed



def test_industry_membership_snapshot_interval_and_observation_schemas():
    from ashare_data.collection.industry_members import (
        normalize_effective_membership,
        normalize_industry_member_snapshot,
        reconcile_membership_snapshots,
    )

    validator = QualityValidator(
        ROOT / "configs/schemas/registry.yaml", ROOT / "configs/quality/rules.yaml"
    )
    collected = datetime(2026, 12, 19, tzinfo=timezone.utc)
    snapshot = normalize_industry_member_snapshot(
        [{"industry_code": "801010", "member_code": "600000.SH"}],
        classification_system="sw", classification_version="2021",
        snapshot_date=date(2026, 12, 18), source="fixture", collected_at=collected,
    )
    snapshot_table, snapshot_report = build_dataset_table(
        snapshot, dataset_name="industry_member_snapshots",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-members-snapshot",
    )
    observations = reconcile_membership_snapshots(snapshot)
    observation_table, observation_report = build_dataset_table(
        observations, dataset_name="industry_membership_observations",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-members-observations",
    )
    effective = normalize_effective_membership(
        [{"industry_code": "801010", "member_code": "600000.SH",
          "valid_from": date(2020, 1, 1), "valid_to": None,
          "available_at": collected, "collected_at": collected}],
        classification_system="sw", classification_version="2021", source="official",
    )
    effective_table, effective_report = build_dataset_table(
        effective, dataset_name="industry_members",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-members-effective",
    )
    assert snapshot_table.num_rows == observation_table.num_rows == effective_table.num_rows == 1
    assert snapshot_report.passed and observation_report.passed and effective_report.passed



def test_industry_daily_preferred_selects_tqcenter_and_retains_conflicts():
    import json
    from ashare_data.collection.industry import select_preferred_industry_daily

    day=date(2026,12,18)
    base={
        "classification_system":"eastmoney_industry",
        "classification_version":"provider_current",
        "industry_code":"BK0475","trade_date":day,
    }
    rows=select_preferred_industry_daily({
        "tqcenter":[{**base,"open":10,"high":12,"low":9,"close":11,"volume":1000,"turnover":10000,"source":"tqcenter"}],
        "akshare":[{**base,"open":10,"high":12,"low":9,"close":10.5,"volume":1000,"turnover":10000,"source":"akshare"}],
    })
    assert len(rows)==1
    assert rows[0]["close"]==11
    assert rows[0]["reconciliation_status"]=="conflict"
    assert json.loads(rows[0]["conflicts_json"])[0]["field"]=="close"
    assert json.loads(rows[0]["field_sources_json"])["close"]=="tqcenter"


def test_industry_daily_coverage_audit_uses_taxonomy_and_calendar_ranges():
    from ashare_data.collection.industry import audit_industry_daily_coverage

    identity=("eastmoney_industry","provider_current","BK0475")
    report=audit_industry_daily_coverage(
        {"preferred":[
            {"classification_system":identity[0],"classification_version":identity[1],
             "industry_code":identity[2],"trade_date":date(2026,12,18)},
        ]},
        expected_trade_dates=[date(2026,12,18),date(2026,12,21)],
        industry_ranges={identity:(date(2026,12,1),None)},
        calendar_baseline_complete=True,
    )
    assert report["status"]=="coverage_gap"
    assert report["sources"]["preferred"]["missing_rows"]==1
