from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.render_daily_bar_backfill_commands import (
    _powershell,
    render_daily_bar_backfill_commands,
)


def _plan(path: Path, *, domain="stock", tasks=None):
    if tasks is None:
        tasks = [{
            "security_code": "600000.SH",
            "preferred_source": "tqcenter",
            "fallback_sources": ["akshare", "baostock"],
            "missing_dates": ["2026-01-06", "2026-01-08"],
            "date_ranges": [
                {"start_date": "2026-01-06", "end_date": "2026-01-06"},
                {"start_date": "2026-01-08", "end_date": "2026-01-08"},
            ],
            "missing_date_count": 2,
        }]
    payload = {
        "plan_version": "1.1.0",
        "domain": domain,
        "status": "review_required" if tasks else "no_backfill_required",
        "source_priority": ["tqcenter", "akshare", "baostock"],
        "input_report_sha256": "a" * 64,
        "calendar_baseline_complete": True,
        "suspension_events_complete": True if domain == "stock" else None,
        "task_count": len(tasks),
        "missing_date_count": sum(task["missing_date_count"] for task in tasks),
        "tasks": tasks,
        "execution": {"performed": False},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_render_backfill_commands_preserves_exact_ranges_and_tqcenter_first(tmp_path):
    payload = render_daily_bar_backfill_commands(_plan(tmp_path / "plan.json"))
    assert payload["command_count"] == 2
    first, second = payload["commands"]
    assert first["preferred_command"][-1] == "tqcenter"
    assert first["fallback_commands"][0][-1] == "akshare"
    assert first["fallback_commands"][1][-1] == "baostock"
    assert first["start_date"] == "2026-01-06"
    assert second["start_date"] == "2026-01-08"
    assert first["run_id"] != second["run_id"]
    assert payload["execution"]["performed"] is False


def test_powershell_contains_only_preferred_source_and_stops_on_failure(tmp_path):
    payload = render_daily_bar_backfill_commands(_plan(tmp_path / "plan.json"))
    script = _powershell(payload, python_executable="python", collector_script="scripts/collect_daily_bars.py")
    assert "--source' 'tqcenter'" in script
    assert "throw 'Preferred source collection failed" in script
    assert "'akshare'" not in script
    assert "'baostock'" not in script


def test_render_rejects_non_stock_domain_until_matching_collector_exists(tmp_path):
    with pytest.raises(ValueError, match="stock-domain"):
        render_daily_bar_backfill_commands(_plan(tmp_path / "index.json", domain="index", tasks=[]))


def test_render_no_gap_plan_emits_no_commands(tmp_path):
    payload = render_daily_bar_backfill_commands(_plan(tmp_path / "empty.json", tasks=[]))
    assert payload["status"] == "no_commands_required"
    assert payload["command_count"] == 0
