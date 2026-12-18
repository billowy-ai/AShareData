"""Parser and summary helpers for the authoritative real-data validation ledger.

The Markdown ledger remains the human-edited source of truth. Parsing it never
upgrades a validation status; only an explicit ledger edit backed by evidence does.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

TEST_ID = re.compile(r"^RT-(\d{3})$")
STATUS_PREFIXES = {
    "已通过": "passed",
    "部分通过": "partial",
    "未验证": "not_tested",
    "环境受限": "environment_limited",
    "失败": "failed",
    "不适用": "not_applicable",
}


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_real_data_validation_ledger(markdown: str) -> dict[str, Any]:
    """Parse RT rows from the ledger's Markdown tables; reject malformed/duplicate IDs."""
    items: list[dict[str, Any]] = []
    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 5 or not TEST_ID.fullmatch(cells[0]):
            continue
        test_id, target, scope, levels, raw_status = cells[:5]
        status = next((value for prefix, value in STATUS_PREFIXES.items()
                       if raw_status.startswith(prefix)), None)
        if status is None and ("待验" in raw_status or "未验证" in raw_status):
            status = "not_tested"
        if status is None:
            raise ValueError(f"{test_id} has an unsupported ledger status: {raw_status}")
        items.append({
            "test_id": test_id, "target": target, "scope": scope,
            "levels": [part.strip() for part in levels.split("-") if part.strip()],
            "status": status, "status_detail": raw_status,
        })
    ids = [item["test_id"] for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate RT test IDs in validation ledger")
    if not items:
        raise ValueError("no RT validation rows found in ledger")
    return summarize_real_data_validation(items)


def summarize_real_data_validation(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Build stable status and L1-L4 counts without interpreting unknown as pass."""
    statuses = Counter(item["status"] for item in items)
    levels = Counter(level for item in items for level in item["levels"])
    allowed = set(STATUS_PREFIXES.values())
    for item in items:
        if item.get("status") not in allowed:
            raise ValueError(f"unsupported status for {item.get('test_id')}")
        if not TEST_ID.fullmatch(str(item.get("test_id", ""))):
            raise ValueError("invalid RT test ID")
    return {
        "item_count": len(items),
        "status_counts": {key: statuses.get(key, 0) for key in STATUS_PREFIXES.values()},
        "level_counts": {f"L{i}": levels.get(f"L{i}", 0) for i in range(1, 5)},
        "passed_count": statuses.get("passed", 0),
        "not_passed_count": len(items) - statuses.get("passed", 0),
        "items": sorted(items, key=lambda item: item["test_id"]),
        "source_of_truth": "docs/real-data-validation-plan.md",
        "status_policy": "ledger_status_only; offline tests and CI do not upgrade real-data status",
    }


def load_real_data_validation_ledger(path: str | Path) -> dict[str, Any]:
    return parse_real_data_validation_ledger(Path(path).read_text(encoding="utf-8"))
