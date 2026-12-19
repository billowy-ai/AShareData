"""Strictly bounded, manual-only real-data smoke execution for initial RT targets."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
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
CORPORATE_ACTION_TARGETS = {
    "RT-051": ("baostock", "query_dividend_data"),
    "RT-052": ("akshare", "stock_history_dividend_detail"),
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
    year: int | None = None,
    year_type: str = "operate",
    ex_date: date | None = None,
    indicator: str = "分红",
    max_rows: int = 100,
    fetch_calendar: Callable[[date, date], list[dict[str, Any]]] | None = None,
    fetch_daily_bars: Callable[[str, date, date], list[dict[str, Any]]] | None = None,
    fetch_index_daily: Callable[[str, date, date], list[dict[str, Any]]] | None = None,
    fetch_index_constituents: Callable[[str, date], list[dict[str, Any]]] | None = None,
    fetch_dividend: Callable[..., list[dict[str, Any]]] | None = None,
    provider_version: str | None = None,
    branch: str | None = None,
    commit_sha: str | None = None,
    repository_root: str | Path | None = None,
) -> dict[str, Any]:
    """Run one known RT sample, persist evidence even on failure, and never retry."""
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid inclusive start_date/end_date are required")
    if (end_date - start_date).days > 9 and not (
        test_id == "RT-051" and (end_date - start_date).days == 364 or
        test_id == "RT-051" and (end_date - start_date).days == 365
    ):
        raise ValueError("smoke date range is limited to 10 calendar days except one-security annual RT-051")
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
    elif test_id in CORPORATE_ACTION_TARGETS:
        provider, api = CORPORATE_ACTION_TARGETS[test_id]
        kind = "corporate_actions"
        if not isinstance(security_code, str) or not security_code.strip():
            raise ValueError(f"{test_id} requires exactly one --security-code")
        if test_id == "RT-051" and (not isinstance(year, int) or not 1990 <= year <= 2100):
            raise ValueError("RT-051 requires one --year between 1990 and 2100")
        if test_id == "RT-051" and (start_date != date(year, 1, 1) or end_date != date(year, 12, 31)):
            raise ValueError("RT-051 date bounds must represent exactly the selected year")
        if test_id == "RT-052" and (type(ex_date) is not date or start_date != ex_date or end_date != ex_date):
            raise ValueError("RT-052 requires start_date=end_date=--ex-date")
        if test_id == "RT-051" and year_type not in {"report", "operate"}:
            raise ValueError("year_type must be report or operate")
        if test_id == "RT-052" and indicator not in {"分红", "配股"}:
            raise ValueError("indicator must be 分红 or 配股")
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
    elif kind == "index_constituents":
        scope = {"indices": [index_code.strip().upper()],
                 "snapshot_date": snapshot_date.isoformat(),
                 "max_rows": max_rows, "max_requests": 1,
                 "temporal_semantics": "snapshot_only"}
    elif test_id == "RT-051":
        scope = {"securities": [security_code.strip().upper()], "year": year,
                 "year_type": year_type, "max_rows": max_rows, "max_requests": 1,
                 "provider_granularity": "one_security_one_year"}
    else:
        scope = {"securities": [security_code.strip().upper()],
                 "ex_date": ex_date.isoformat(), "indicator": indicator,
                 "max_rows": max_rows, "max_requests": 1}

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
        elif kind == "index_constituents":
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
        else:
            if fetch_dividend is None:
                if provider == "baostock":
                    from .collection.corporate_actions import fetch_baostock_dividend_year
                    fetch_dividend = lambda code, selected_year, selected_year_type, limit: [
                        {"security_code": code, **row} for row in fetch_baostock_dividend_year(
                            code, selected_year, year_type=selected_year_type, max_rows=limit
                        )
                    ]
                else:
                    from .collection.corporate_actions import fetch_akshare_dividend_detail
                    fetch_dividend = lambda code, selected_ex_date, selected_indicator, limit: (
                        fetch_akshare_dividend_detail(
                            code, selected_ex_date, indicator=selected_indicator, max_rows=limit
                        )
                    )
            if test_id == "RT-051":
                raw_rows = fetch_dividend(security_code, year, year_type, max_rows)
            else:
                raw_rows = fetch_dividend(security_code, ex_date, indicator, max_rows)
            if not raw_rows:
                raise RuntimeError(f"{provider} returned no corporate-action rows for the bounded query")
            if len(raw_rows) > max_rows:
                raise ValueError(f"corporate-action response exceeds max_rows={max_rows}")
            # Preserve source-native rows only. Canonical economic mapping is a separate L2 task.
            quality = {"normalization_status": "not_attempted",
                       "reason": "L2 source-semantic mapping requires independent verification"}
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
    # Hash finalized artifacts to detect accidental modification or path mix-ups.
    # evidence.json is excluded to avoid a self-referential digest.
    artifact_integrity = {
        "algorithm": "sha256",
        "artifacts": {
            "raw": {"path": str(raw_path.resolve()), "sha256": sha256(raw_path.read_bytes()).hexdigest(), "size_bytes": raw_path.stat().st_size},
            "normalized": {"path": str(normalized_path.resolve()), "sha256": sha256(normalized_path.read_bytes()).hexdigest(), "size_bytes": normalized_path.stat().st_size},
            "report": {"path": str(report_path.resolve()), "sha256": sha256(report_path.read_bytes()).hexdigest(), "size_bytes": report_path.stat().st_size},
        },
    }
    manifest_path = target / "manifest.json"
    manifest = {
        "manifest_schema_version": "1.0.0",
        "test_id": test_id, "run_id": run_id, "provider": provider, "api": api,
        "branch": branch, "commit": commit_sha, "tested_at": collected_at.isoformat(),
        "scope": scope, "artifacts": artifact_integrity["artifacts"],
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                 indent=2, default=_json_default) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha256 = sha256(manifest_bytes).hexdigest()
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
                         "run_id": run_id, "manifest_path": str(manifest_path.resolve()),
                         "manifest_id": manifest_sha256, "manifest_sha256": manifest_sha256,
                         "manifest_required": True, "artifact_integrity": artifact_integrity},
            "issues": issues,
            "notes": "Manual-only bounded smoke; L1 only. No automatic retry or independent L2-L4 verification.",
        }]
    }
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                             encoding="utf-8")
    return report
