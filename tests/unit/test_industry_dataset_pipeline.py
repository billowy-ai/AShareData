from datetime import date, datetime, timezone
from decimal import Decimal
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
            "open": Decimal("10"), "high": Decimal("11"), "low": Decimal("9"),
            "close": Decimal("10.5"), "volume": Decimal("1200"),
            "turnover": Decimal("345000"), "source": "akshare",
            "collected_at": collected,
        }],
        dataset_name="industry_daily",
        registry_path=ROOT / "configs/schemas/registry.yaml",
        validator=validator, run_id="industry-daily-schema",
        expected_start_date=date(2026, 12, 1), expected_end_date=date(2026, 12, 10),
    )
    assert master.num_rows == daily.num_rows == 1
    assert master_report.passed and daily_report.passed
