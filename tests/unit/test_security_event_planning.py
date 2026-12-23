from datetime import date

import pytest

from ashare_data.security_event_planning import (
    plan_cninfo_announcement_queries,
    validate_cninfo_announcement_plan,
)


def test_plan_expands_securities_categories_and_seven_day_windows():
    plan = plan_cninfo_announcement_queries(
        ["600000.sh", "000001.sz"],
        date(2026, 1, 1), date(2026, 1, 15),
    )

    assert plan["security_count"] == 2
    assert plan["window_count"] == 3
    assert plan["request_count"] == 18
    assert plan["execution_status"] == "not_executed"
    assert plan["coverage_complete"] is False
    assert plan["requests"][0]["start_date"] == "2026-01-01"
    assert plan["requests"][0]["end_date"] == "2026-01-07"
    assert plan["requests"][1]["start_date"] == "2026-01-08"
    assert plan["requests"][2]["end_date"] == "2026-01-15"
    assert validate_cninfo_announcement_plan(plan) is plan


def test_plan_request_ids_are_deterministic_and_windows_never_exceed_seven_days():
    first = plan_cninfo_announcement_queries(
        ["600000.SH"], date(2026, 1, 1), date(2026, 1, 31),
        categories=["风险提示"],
    )
    second = plan_cninfo_announcement_queries(
        ["600000.SH"], date(2026, 1, 1), date(2026, 1, 31),
        categories=["风险提示"],
    )
    assert [row["request_id"] for row in first["requests"]] == [
        row["request_id"] for row in second["requests"]
    ]
    assert all(
        (date.fromisoformat(row["end_date"]) - date.fromisoformat(row["start_date"])).days <= 6
        for row in first["requests"]
    )


def test_plan_rejects_duplicate_codes_categories_and_unknown_category():
    with pytest.raises(ValueError, match="unique"):
        plan_cninfo_announcement_queries(
            ["600000.SH", "600000.SH"], date(2026, 1, 1), date(2026, 1, 2),
        )
    with pytest.raises(ValueError, match="unique"):
        plan_cninfo_announcement_queries(
            ["600000.SH"], date(2026, 1, 1), date(2026, 1, 2),
            categories=["风险提示", "风险提示"],
        )
    with pytest.raises(ValueError, match="unsupported"):
        plan_cninfo_announcement_queries(
            ["600000.SH"], date(2026, 1, 1), date(2026, 1, 2),
            categories=["全部"],
        )


def test_plan_rejects_request_explosion_before_materializing_requests():
    with pytest.raises(ValueError, match="exceeding"):
        plan_cninfo_announcement_queries(
            ["600000.SH", "000001.SZ"], date(2020, 1, 1), date(2026, 1, 1),
            max_requests=10,
        )


def test_plan_validation_detects_tampered_request_identity_and_page_limit():
    plan = plan_cninfo_announcement_queries(
        ["600000.SH"], date(2026, 1, 1), date(2026, 1, 2),
        categories=["风险提示"],
    )
    plan["requests"][0]["end_date"] = "2026-01-03"
    with pytest.raises(ValueError, match="identity mismatch"):
        validate_cninfo_announcement_plan(plan)
