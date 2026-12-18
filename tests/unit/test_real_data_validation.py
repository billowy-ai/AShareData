from __future__ import annotations

import pytest

from ashare_data.real_data_validation import (
    parse_real_data_validation_ledger,
    summarize_real_data_validation,
)


def test_parse_ledger_keeps_real_validation_status_separate_from_ci():
    ledger = """| ID | Test | Scope | Level | Status |
|---|---|---|---|---|
| RT-001 | Securities | CN | L1-L2 | 部分通过：small sample |
| RT-002 | Calendar | CN | L2 | 已通过 |
| RT-003 | TQ client | Windows | L1 | 环境受限 |
"""
    report = parse_real_data_validation_ledger(ledger)
    assert report["item_count"] == 3
    assert report["status_counts"]["partial"] == 1
    assert report["status_counts"]["passed"] == 1
    assert report["status_counts"]["environment_limited"] == 1
    assert report["level_counts"] == {"L1": 2, "L2": 2, "L3": 0, "L4": 0}
    assert report["not_passed_count"] == 2


def test_parser_rejects_unknown_status_and_duplicate_ids():
    with pytest.raises(ValueError, match="unsupported ledger status"):
        parse_real_data_validation_ledger(
            "| RT-001 | x | y | L1 | surprise |"
        )
    duplicate = """| RT-001 | A | B | L1 | 未验证 |
| RT-001 | A | B | L1 | 未验证 |"""
    with pytest.raises(ValueError, match="duplicate"):
        parse_real_data_validation_ledger(duplicate)


def test_summary_rejects_invalid_ids_and_statuses():
    with pytest.raises(ValueError):
        summarize_real_data_validation([{
            "test_id": "RT-001", "status": "pass", "levels": ["L1"]
        }])



def test_offline_implementation_does_not_count_as_real_validation():
    ledger = """| RT-030 | Daily bars | CN | L4 | 离线链路已测，真实来源端到端待验 |
| RT-044 | Constituents | CN | L4 | 代码/离线 CI 通过，真实数据未验证 |
"""
    report = parse_real_data_validation_ledger(ledger)
    assert report["status_counts"]["not_tested"] == 2
    assert report["passed_count"] == 0


def test_actual_project_ledger_contains_114_unique_rt_items():
    from pathlib import Path

    path = Path(__file__).parents[2] / "docs" / "real-data-validation-plan.md"
    report = parse_real_data_validation_ledger(path.read_text(encoding="utf-8"))
    assert report["item_count"] == 114
    assert report["items"][0]["test_id"] == "RT-001"
    assert report["items"][-1]["test_id"] == "RT-114"
    assert report["status_counts"]["not_tested"] >= 90
