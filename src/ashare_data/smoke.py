"""Strictly bounded, manual-only real-data smoke execution for initial RT targets."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

CALENDAR_TARGETS = {
    "RT-007": ("baostock", "query_trade_dates"),
    "RT-008": ("akshare", "calendar_trade_date_hist_sina"),
}
DAILY_BAR_TARGETS = {
    "RT-017": ("baostock", "query_history_k_data_plus"),
    "RT-018": ("akshare", "stock_zh_a_hist_em"),
}
INDEX_DAILY_TARGETS = {
    "RT-032": ("baostock", "query_history_k_data_plus"),
    "RT-033": ("akshare", "index_zh_hist_em"),
}
INDEX_CONSTITUENT_TARGETS = {
    "RT-038": ("baostock", "historical_index_constituents"),
    "RT-039": ("akshare", "index_stock_cons_weight_csindex"),
}


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"unsupported smoke evidence value: {type(value).__name__}")


def _git_identity(root: Path) -> tuple[str, str]:
    branch = os.environ.get("GITHUB_REF_NAME")
    commit = os.environ.get("GITHUB_SHA")
    if not branch:
        result = subprocess.run(["git", "branch", "--show-current"], cwd=root,
                                capture_output=True, text=True, check=False)
        branch = result.stdout.strip() if result.returncode == 0 else ""
    if not commit:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                capture_output=True, text=True, check=False)
        commit = result.stdout.strip() if result.returncode == 0 else ""
    if not branch or not commit:
        raise RuntimeError("cannot determine Git branch and commit; run inside a Git checkout")
    return branch, commit


def run_bounded_real_data_smoke(
    *,
    test_id: str,
    start_date: date,
    end_date: date,
    output_dir: str | Path,
    security_code: str | None = None,
    index_code: str | None = None,
    snapshot_date: date | None = None,
    max_rows: int = 100,
    fetch_calendar: Callable[[date, date], list[dict[str, Any]]] | None = None,
    fetch_daily_bars: Callable[[str, date, date], list[dict[str, Any]]] | None = None,
    fetch_index_daily: Callable[[str, date, date], list[dict[str, Any]]] | None = None,
    fetch_index_constituents: Callable[[str, date], list[dict[str, Any]]] | None = None,
    provider_version: str | None = None,
    branch: str | None = None,
    commit_sha: str | None = None,
    repository_root: str | Path | None = None,
) -> dict[str, Any]:
    """Run one known RT sample, persist evidence even on failure, and never retry."""
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid inclusive start_date/end_date are required")
    if (end_date - start_date).days > 9:
        raise ValueError("smoke date range is limited to 10 calendar days")
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 100:
        raise ValueError("max_rows must be between 1 and 100")
    if test_id in CALENDAR_TARGETS:
        provider, api = CALENDAR_TARGETS[test_id]
        kind = "calendar"
    elif test_id in DAILY_BAR_TARGETS:
        provider, api = DAILY_BAR_TARGETS[test_id]
        kind = "daily_bars"
        if not isinstance(security_code, str) or not security_code.strip():
            raise ValueError(f"{test_id} requires exactly one --security-code")
    elif test_id in INDEX_DAILY_TARGETS:
        provider, api = INDEX_DAILY_TARGETS[test_id]
        kind = "index_daily"
        if not isinstance(index_code, str) or not index_code.strip():
            raise ValueError(f"{test_id} requires exactly one --index-code")
    elif test_id in INDEX_CONSTITUENT_TARGETS:
        provider, api = INDEX_CONSTITUENT_TARGETS[test_id]
        kind = "index_constituents"
        if not isinstance(index_code, str) or not index_code.strip():
            raise ValueError(f"{test_id} requires exactly one --index-code")
        if type(snapshot_date) is not date or start_date != snapshot_date or end_date != snapshot_date:
            raise ValueError(f"{test_id} requires start_date=end_date=snapshot_date")
        if index_code.strip().upper() != "000016.SH":
            raise ValueError("initial constituent Smoke is restricted to CSI 50 (000016.SH)")
        if max_rows < 50:
            raise ValueError("CSI 50 constituent Smoke requires max_rows between 50 and 100")
    else:
        raise ValueError(f"{test_id} is not enabled for the initial bounded smoke runner")

    root = Path(repository_root) if repository_root else Path(__file__).resolve().parents[2]
    if branch is None or commit_sha is None:
        detected_branch, detected_commit = _git_identity(root)
        branch = branch or detected_branch
        commit_sha = commit_sha or detected_commit
    if provider_version is None:
        provider_version = version(provider)

    run_id = f"smoke-{test_id.lower()}-{uuid4().hex[:12]}"
    collected_at = datetime.now(timezone.utc)
    target = Path(output_dir) / run_id
    target.mkdir(parents=True, exist_ok=False)
    raw_path, normalized_path = target / "raw.jsonl", target / "normalized.jsonl"
    report_path, evidence_path = target / "report.json", target / "evidence.json"
    raw_rows: list[dict[str, Any]] = []
    normalized_rows: list[dict[str, Any]] = []
    quality: dict[str, Any] = {}
    execution_error_type: str | None = None

    if kind == "calendar":
        scope = {"market": "CN", "date_from": start_date.isoformat(),
                 "date_to": end_date.isoformat(), "max_rows": max_rows, "max_requests": 1}
    elif kind == "daily_bars":
        scope = {"securities": [security_code.strip().upper()],
                 "date_from": start_date.isoformat(), "date_to": end_date.isoformat(),
                 "max_rows": max_rows, "max_requests": 1, "adjustment": "none"}
    elif kind == "index_daily":
        scope = {"indices": [index_code.strip().upper()],
                 "date_from": start_date.isoformat(), "date_to": end_date.isoformat(),
                 "max_rows": max_rows, "max_requests": 1, "adjustment": "none"}
    else:
        scope = {"indices": [index_code.strip().upper()],
                 "snapshot_date": snapshot_date.isoformat(),
                 "max_rows": max_rows, "max_requests": 1,
                 "temporal_semantics": "snapshot_only"}

    try:
        if kind == "calendar":
            if fetch_calendar is None:
                if provider == "baostock":
                    from .collection.calendar import fetch_baostock_trade_calendar
                    fetch_calendar = fetch_baostock_trade_calendar
                else:
                    from .collection.calendar import fetch_akshare_trading_dates
                    fetch_calendar = fetch_akshare_trading_dates
            raw_rows = fetch_calendar(start_date, end_date)
            if not raw_rows:
                raise RuntimeError(f"{provider} returned no calendar rows")
            if len(raw_rows) > max_rows:
                raise ValueError(f"calendar response exceeds max_rows={max_rows}")
            from .calendar import reconcile_market_trade_calendar
            normalized_rows, warnings = reconcile_market_trade_calendar(
                {provider: raw_rows}, market="CN", collected_at=collected_at,
                start_date=start_date, end_date=end_date, primary_source=provider,
            )
            if not normalized_rows:
                raise RuntimeError(f"{provider} calendar normalization returned no rows")
            quality = {"normalization_passed": True, "conflict_warnings": warnings}
        elif kind == "daily_bars":
            if fetch_daily_bars is None:
                if provider == "baostock":
                    from .collection.daily_bars import fetch_baostock_daily_bars
                    fetch_daily_bars = fetch_baostock_daily_bars
                else:
                    from .collection.daily_bars import fetch_akshare_daily_bars
                    fetch_daily_bars = fetch_akshare_daily_bars
            raw_rows = fetch_daily_bars(security_code, start_date, end_date)
            if not raw_rows:
                raise RuntimeError(f"{provider} returned no daily bars for {security_code}")
            from .collection.daily_bars import baostock_collector, akshare_collector
            from .collection.protocol import CollectionRequest
            from .dataset_pipeline import build_dataset_table
            from .quality.validator import QualityValidator

            collector = baostock_collector() if provider == "baostock" else akshare_collector()
            collector.fetch_one = lambda code, start, end: raw_rows
            request = CollectionRequest(
                provider, "stock_daily", run_id, start_date=start_date, end_date=end_date,
                security_codes=(security_code.strip().upper(),),
                parameters={"adjustment": "none", "max_rows": max_rows, "max_securities": 1},
            )
            normalized_rows = collector.collect(request)
            validator = QualityValidator(
                root / "configs/schemas/registry.yaml", root / "configs/quality/rules.yaml"
            )
            table, report = build_dataset_table(
                normalized_rows, dataset_name="stock_daily",
                registry_path=root / "configs/schemas/registry.yaml", validator=validator,
                run_id=run_id, max_rows=max_rows,
                expected_start_date=start_date, expected_end_date=end_date,
            )
            quality = {"quality_passed": bool(report.passed), "row_count": table.num_rows,
                       "quality_findings": report.to_dict() if hasattr(report, "to_dict") else str(report)}
        elif kind == "index_daily":
            if fetch_index_daily is None:
                if provider == "baostock":
                    from .collection.index_daily import fetch_baostock_index_daily_bars
                    fetch_index_daily = fetch_baostock_index_daily_bars
                else:
                    from .collection.index_daily import fetch_akshare_index_daily_bars
                    fetch_index_daily = fetch_akshare_index_daily_bars
            raw_rows = fetch_index_daily(index_code, start_date, end_date)
            if not raw_rows:
                raise RuntimeError(f"{provider} returned no index bars for {index_code}")
            from .collection.index_daily import baostock_index_collector, akshare_index_collector
            from .collection.protocol import CollectionRequest
            from .dataset_pipeline import build_dataset_table
            from .quality.validator import QualityValidator

            collector = baostock_index_collector() if provider == "baostock" else akshare_index_collector()
            collector.fetch_one = lambda code, start, end: raw_rows
            request = CollectionRequest(
                provider, "index_daily", run_id, start_date=start_date, end_date=end_date,
                security_codes=(index_code.strip().upper(),),
                parameters={"adjustment": "none", "max_rows": max_rows, "max_securities": 1},
            )
            normalized_rows = collector.collect(request)
            validator = QualityValidator(
                root / "configs/schemas/registry.yaml", root / "configs/quality/rules.yaml"
            )
            table, report = build_dataset_table(
                normalized_rows, dataset_name="index_daily",
                registry_path=root / "configs/schemas/registry.yaml", validator=validator,
                run_id=run_id, max_rows=max_rows,
                expected_start_date=start_date, expected_end_date=end_date,
            )
            quality = {"quality_passed": bool(report.passed), "row_count": table.num_rows,
                       "quality_findings": report.to_dict() if hasattr(report, "to_dict") else str(report)}
        else:
            if fetch_index_constituents is None:
                if provider == "baostock":
                    from .collection.index_constituents import fetch_baostock_index_constituents
                    fetch_index_constituents = fetch_baostock_index_constituents
                else:
                    from .collection.index_constituents import fetch_akshare_current_index_constituents
                    fetch_index_constituents = fetch_akshare_current_index_constituents
            raw_rows = fetch_index_constituents(index_code, snapshot_date)
            if not raw_rows:
                raise RuntimeError(f"{provider} returned no constituent rows for {index_code}")
            if len(raw_rows) > max_rows:
                raise ValueError(f"constituent response exceeds max_rows={max_rows}")
            from .collection.index_constituents import normalize_index_constituent_snapshot
            from .dataset_pipeline import build_dataset_table
            from .quality.validator import QualityValidator

            if provider == "baostock":
                normalized_rows = normalize_index_constituent_snapshot(
                    raw_rows, index_code=index_code, snapshot_date=snapshot_date,
                    source=provider, columns={"security_code": "code", "security_name": "code_name"},
                    source_update_date_field="updateDate",
                )
            else:
                normalized_rows = normalize_index_constituent_snapshot(
                    raw_rows, index_code=index_code, snapshot_date=snapshot_date,
                    source=provider,
                    columns={"security_code": "成分券代码", "security_name": "成分券名称",
                             "weight": "权重"},
                )
            validator = QualityValidator(
                root / "configs/schemas/registry.yaml", root / "configs/quality/rules.yaml"
            )
            table, report = build_dataset_table(
                normalized_rows, dataset_name="index_constituent_snapshots",
                registry_path=root / "configs/schemas/registry.yaml", validator=validator,
                run_id=run_id, max_rows=max_rows,
            )
            quality = {"quality_passed": bool(report.passed), "row_count": table.num_rows,
                       "quality_findings": report.to_dict() if hasattr(report, "to_dict") else str(report)}
    except Exception as exc:
        execution_error_type = type(exc).__name__
        quality = {**quality, "execution_error_type": execution_error_type}

    raw_path.write_text("".join(json.dumps(row, ensure_ascii=False, default=_json_default) + "\n"
                                for row in raw_rows), encoding="utf-8")
    normalized_path.write_text("".join(json.dumps(row, ensure_ascii=False, default=_json_default) + "\n"
                                       for row in normalized_rows), encoding="utf-8")
    result_status = ("failed" if execution_error_type else
                     "quality_failed" if quality.get("quality_passed") is False else "completed")
    report = {
        "test_id": test_id, "run_id": run_id, "provider": provider, "api": api,
        "provider_version": provider_version, "tested_at": collected_at.isoformat(),
        "scope": scope, "raw_row_count": len(raw_rows),
        "normalized_row_count": len(normalized_rows), "quality": quality,
        "status": result_status, "error_type": execution_error_type,
        "raw_path": str(raw_path.resolve()), "normalized_path": str(normalized_path.resolve()),
        "evidence_path": str(evidence_path.resolve()),
        "interpretation": "L1 response smoke only; L2-L4 require independent verification.",
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")
    levels = {"L1": "failed" if execution_error_type else "passed",
              "L2": "not_tested", "L3": "not_tested", "L4": "not_tested"}
    issues = [execution_error_type] if execution_error_type else (
        ["quality_validation_failed"] if result_status == "quality_failed" else []
    )
    evidence = {
        "evidence_records": [{
            "test_id": test_id, "tested_at": collected_at.isoformat(),
            "provider": provider, "api": api, "provider_version": provider_version,
            "branch": branch, "commit": commit_sha, "scope": scope, "levels": levels,
            "evidence": {"raw": str(raw_path.resolve()), "report": str(report_path.resolve()),
                         "run_id": run_id},
            "issues": issues,
            "notes": "Manual-only bounded smoke; L1 only. No automatic retry or independent L2-L4 verification.",
        }]
    }
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                             encoding="utf-8")
    return report
