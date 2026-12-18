"""Evidence-based, metadata-only data health analysis.

The analyzer deliberately reports unknown when the catalog lacks evidence. It never
reads Parquet payloads or makes live provider requests.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

DIMENSIONS = ("completeness", "accuracy", "timeliness", "consistency", "reliability", "lineage")
DEFAULT_WEIGHTS = {name: 1.0 for name in DIMENSIONS}


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None)


def analyze_data_health(
    catalog: Any,
    *,
    as_of: datetime | None = None,
    freshness_days: int = 7,
    reliability_window_days: int = 30,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Analyze catalog metadata only; scores require explicit, assessable evidence."""
    if freshness_days < 0:
        raise ValueError("freshness_days must be non-negative")
    if reliability_window_days <= 0:
        raise ValueError("reliability_window_days must be positive")
    effective_weights = dict(DEFAULT_WEIGHTS)
    if weights is not None:
        unknown = set(weights) - set(DIMENSIONS)
        if unknown:
            raise ValueError(f"unknown health dimensions: {sorted(unknown)}")
        for key, value in weights.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise ValueError(f"weight for {key} must be a non-negative number")
            effective_weights[key] = float(value)
    if sum(effective_weights.values()) <= 0:
        raise ValueError("at least one health dimension weight must be positive")

    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    inventory = catalog.health_inventory(reliability_window_days=reliability_window_days)
    source_by_id = {item["source_id"]: item for item in inventory["sources"]}
    dataset_reports = []

    for item in inventory["datasets"]:
        dims = {name: {"status": "unknown", "score": None, "evidence": []} for name in DIMENSIONS}
        manifest_id = item.get("latest_manifest_id")
        if not manifest_id:
            dataset_reports.append({
                "dataset_name": item["dataset_name"], "layer": item["layer"],
                "status": "not_assessed", "score": None, "assessed_dimensions": 0,
                "dimensions": dims, "manifest_id": None,
            })
            continue

        row_count = item.get("row_count")
        file_count = item.get("file_count")
        registered_files = item.get("registered_file_count")
        complete = (row_count is not None and row_count > 0 and file_count is not None
                    and file_count > 0 and registered_files == file_count)
        dims["completeness"] = {
            "status": "pass" if complete else "fail",
            "score": 100.0 if complete else 0.0,
            "evidence": [{"row_count": row_count, "manifest_file_count": file_count,
                          "registered_file_count": registered_files,
                          "file_registration_complete": registered_files == file_count}],
        }
        quality = item.get("quality_status")
        if quality in {"passed", "failed"}:
            dims["accuracy"] = {
                "status": "pass" if quality == "passed" else "fail",
                "score": 100.0 if quality == "passed" else 0.0,
                "evidence": [{"manifest_quality_status": quality}],
            }
        else:
            dims["accuracy"]["evidence"].append({"manifest_quality_status": quality or "missing"})

        max_date = item.get("max_date")
        if max_date is not None:
            age_days = (now.date() - (max_date if isinstance(max_date, date) else date.fromisoformat(str(max_date)))).days
            future_dated = age_days < 0
            fresh = 0 <= age_days <= freshness_days
            dims["timeliness"] = {
                "status": "warning" if future_dated or not fresh else "pass",
                "score": 0.0 if future_dated else (100.0 if fresh else max(0.0, 100.0 * (1 - age_days / max(freshness_days * 2, 1)))),
                "evidence": [{"max_data_date": _iso(max_date), "age_days": age_days,
                              "threshold_days": freshness_days, "future_dated": future_dated}],
            }
        else:
            dims["timeliness"]["evidence"].append({"max_data_date": None, "reason": "manifest has no data-date boundary"})

        source_id = item.get("source_id")
        if source_id and source_id in source_by_id:
            dims["consistency"] = {
                "status": "pass", "score": 100.0,
                "evidence": [{"source_id": source_id, "source_registered": True,
                              "schema_registry_version": item.get("schema_registry_version")}],
            }
            source_status = source_by_id[source_id].get("status")
            measured = int(source_by_id[source_id].get("measured_attempt_count") or 0)
            successes = int(source_by_id[source_id].get("success_count") or 0)
            failures = int(source_by_id[source_id].get("failure_count") or 0)
            if measured:
                success_rate = successes / measured
                sample_sufficient = measured >= 5
                reliability_status = (
                    "warning" if not sample_sufficient else
                    "fail" if success_rate < 0.95 else
                    "pass" if success_rate >= 0.99 else "warning"
                )
                dims["reliability"] = {
                    "status": reliability_status, "score": round(success_rate * 100, 2),
                    "evidence": [{"measured_attempt_count": measured, "success_count": successes,
                                  "failure_count": failures, "success_rate": round(success_rate, 4),
                                  "minimum_samples_for_pass": 5, "window_days": reliability_window_days,
                                  "source_registry_status": source_status}],
                }
            else:
                dims["reliability"]["evidence"].append({
                    "source_registry_status": source_status,
                    "reason": "no measured collection attempts in the rolling window",
                })
        elif source_id is None:
            dims["consistency"]["evidence"].append({"source_id": None, "reason": "source not recorded"})
            dims["reliability"]["evidence"].append({"reason": "source not recorded"})
        else:
            dims["consistency"]["status"] = "fail"
            dims["consistency"]["score"] = 0.0
            dims["consistency"]["evidence"].append({"source_id": source_id, "source_registered": False})

        parents = item.get("parent_count")
        if item["layer"] == "RAW":
            dims["lineage"] = {"status": "pass", "score": 100.0,
                               "evidence": [{"layer": "RAW", "parent_count": parents}]}
        elif parents is not None and parents > 0:
            dims["lineage"] = {"status": "pass", "score": 100.0,
                               "evidence": [{"parent_manifest_count": parents}]}
        else:
            dims["lineage"]["evidence"].append({"parent_manifest_count": parents,
                                                  "reason": "non-RAW manifest has no registered parent"})

        assessed = [(key, value) for key, value in dims.items()
                    if value["score"] is not None and effective_weights[key] > 0]
        denominator = sum(effective_weights[key] for key, _ in assessed)
        score = (sum(value["score"] * effective_weights[key] for key, value in assessed) / denominator
                 if denominator else None)
        statuses = [value["status"] for value in dims.values()]
        status = ("fail" if "fail" in statuses else
                  "warning" if "warning" in statuses else
                  "pass" if assessed and all(s == "pass" for s in statuses) else
                  "partial" if assessed else "not_assessed")
        dataset_reports.append({
            "dataset_name": item["dataset_name"], "layer": item["layer"],
            "status": status, "score": round(score, 2) if score is not None else None,
            "assessed_dimensions": len(assessed), "dimensions": dims,
            "manifest_id": manifest_id, "dataset_version": item.get("latest_version"),
            "source_id": source_id, "row_count": row_count,
            "data_range": {"min_date": _iso(item.get("min_date")), "max_date": _iso(max_date)},
        })

    assessed_datasets = [item for item in dataset_reports if item["score"] is not None]
    total = len(dataset_reports)
    critical_findings = []
    for item in dataset_reports:
        for dimension, result in item["dimensions"].items():
            if result["status"] in {"fail", "warning"}:
                critical_findings.append({
                    "dataset_name": item["dataset_name"], "dimension": dimension,
                    "status": result["status"], "evidence": result["evidence"],
                })
    assessed_dimension_count = sum(item["assessed_dimensions"] for item in dataset_reports)
    possible_dimension_count = total * len(DIMENSIONS)
    return {
        "report_schema_version": "1.0.0",
        "generated_at": now.isoformat(),
        "assessment_scope": "metadata_catalog_only",
        "status": "not_assessed" if not total or not assessed_datasets else
                  "fail" if any(item["status"] == "fail" for item in dataset_reports) else
                  "warning" if any(item["status"] == "warning" for item in dataset_reports) else
                  "partial" if len(assessed_datasets) < total or any(item["status"] != "pass" for item in dataset_reports) else "pass",
        "aggregate_score": None,
        "aggregate_score_status": "not_calculated",
        "aggregate_score_reason": (
            "Dataset criticality and domain-specific coverage denominators are not configured; "
            "a simple mean across unlike datasets would be misleading."
        ),
        "critical_findings": critical_findings,
        "coverage": {"dataset_count": total, "assessed_dataset_count": len(assessed_datasets),
                     "assessed_ratio": round(len(assessed_datasets) / total, 4) if total else 0.0,
                     "assessed_dimension_count": assessed_dimension_count,
                     "possible_dimension_count": possible_dimension_count,
                     "assessed_dimension_ratio": round(assessed_dimension_count / possible_dimension_count, 4)
                     if possible_dimension_count else 0.0},
        "weights": effective_weights,
        "thresholds": {"freshness_days": freshness_days, "reliability_window_days": reliability_window_days},
        "limitations": [
            "Metadata-only analysis; Parquet payloads are not scanned.",
            "A configured or validated source registry flag is not a measured runtime success rate.",
            "PIT leakage and RT-001..RT-114 real-data acceptance require dedicated evidence and are not inferred here.",
            "Unknown dimensions are excluded from scores and remain visible as unknown.",
        ],
        "sources": [{
            "source_id": s["source_id"], "registry_status": s["status"],
            "measured_attempt_count": int(s.get("measured_attempt_count") or 0),
            "success_count": int(s.get("success_count") or 0),
            "failure_count": int(s.get("failure_count") or 0),
            "reused_count": int(s.get("reused_count") or 0),
            "runtime_reliability": (
                round(int(s.get("success_count") or 0) /
                      int(s.get("measured_attempt_count") or 1), 4)
                if int(s.get("measured_attempt_count") or 0) else "unknown"
            ),
            "last_success_at": _iso(s.get("last_success_at")),
            "last_failure_at": _iso(s.get("last_failure_at")),
        } for s in inventory["sources"]],
        "datasets": dataset_reports,
        "real_data_validation": {"ledger": "docs/real-data-validation-plan.md",
                                 "status": "not_assessed_by_metadata_catalog",
                                 "note": "No RT item is upgraded by this report."},
    }


def write_health_report(report: dict[str, Any], output_path: str | Path) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") != payload:
        raise FileExistsError(f"refusing to overwrite different health report: {target}")
    if not target.exists():
        target.write_text(payload, encoding="utf-8")
    return target
