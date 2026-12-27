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
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc).isoformat()
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None)


def analyze_data_health(
    catalog: Any,
    *,
    as_of: datetime | None = None,
    freshness_days: int = 7,
    reliability_window_days: int = 30,
    weights: dict[str, float] | None = None,
    validation_ledger: dict[str, Any] | None = None,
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
    evidence_inventory = (catalog.health_evidence_inventory()
                         if hasattr(catalog, "health_evidence_inventory") else {})
    coverage_targets = evidence_inventory.get("health_coverage_targets", [])
    coverage_observations = evidence_inventory.get("health_coverage_observations", [])
    comparisons = evidence_inventory.get("health_comparison_results", [])
    pit_findings = evidence_inventory.get("health_pit_findings", [])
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

        dataset_name = item["dataset_name"]
        row_count = item.get("row_count")
        file_count = item.get("file_count")
        registered_files = item.get("registered_file_count")
        file_complete = (row_count is not None and row_count > 0 and file_count is not None
                         and file_count > 0 and registered_files == file_count)
        coverage_for_dataset = [target for target in coverage_targets if target["dataset_name"] == dataset_name]
        coverage_evidence, coverage_scores = [], []
        for target in coverage_for_dataset:
            observations = [obs for obs in coverage_observations
                            if obs["target_id"] == target["target_id"] and obs["measured_at"] <= now]
            if not observations:
                coverage_evidence.append({"scope_key": target["scope_key"], "expected_count": target["expected_count"],
                                          "denominator_evidence": json.loads(target.get("denominator_evidence_json") or "{}"),
                                          "status": "unknown", "reason": "no coverage observation"})
                continue
            observation = max(observations, key=lambda obs: obs["measured_at"])
            ratio = min(observation["observed_count"] / target["expected_count"], 1.0)
            coverage_scores.append(ratio * 100)
            coverage_evidence.append({
                "scope_key": target["scope_key"], "expected_count": target["expected_count"],
                "denominator_evidence": json.loads(target.get("denominator_evidence_json") or "{}"),
                "observed_count": observation["observed_count"], "coverage_ratio": round(ratio, 4),
                "measured_at": _iso(observation["measured_at"]),
                "evidence": json.loads(observation["evidence_json"]),
            })
        # Use the weakest explicitly measured scope so a well-covered small scope cannot mask a gap elsewhere.
        coverage_score = min(coverage_scores) if coverage_scores else None
        coverage_status = ("pass" if coverage_score >= 99.0 else
                           "warning" if coverage_score >= 95.0 else "fail") if coverage_score is not None else "unknown"
        completeness_status = (
            "fail" if not file_complete else
            coverage_status if coverage_score is not None else "unknown"
        )
        completeness_score = (
            min(100.0 if file_complete else 0.0, coverage_score)
            if coverage_score is not None else (0.0 if not file_complete else None)
        )
        dims["completeness"] = {
            "status": completeness_status,
            "score": completeness_score,
            "evidence": [{"row_count": row_count, "manifest_file_count": file_count,
                          "registered_file_count": registered_files,
                          "file_registration_complete": registered_files == file_count,
                          "coverage_targets": coverage_evidence,
                          "coverage_basis": "explicit registered denominators only",
                          "coverage_aggregation": "minimum_scope_coverage"}],
        }
        quality = item.get("quality_status")
        comparisons_for_dataset = [entry for entry in comparisons
                                   if entry["dataset_name"] == dataset_name and entry["measured_at"] <= now]
        latest_comparisons = {}
        for entry in comparisons_for_dataset:
            key = (entry["comparison_type"], entry["left_source"], entry["right_source"])
            if key not in latest_comparisons or entry["measured_at"] > latest_comparisons[key]["measured_at"]:
                latest_comparisons[key] = entry
        comparison_evidence, comparison_scores = [], []
        for entry in latest_comparisons.values():
            rate = entry["mismatch_count"] / entry["sample_count"]
            comparison_scores.append(max(0.0, 100.0 * (1.0 - rate)))
            comparison_evidence.append({
                "comparison_type": entry["comparison_type"], "left_source": entry["left_source"],
                "right_source": entry["right_source"], "sample_count": entry["sample_count"],
                "mismatch_count": entry["mismatch_count"], "mismatch_rate": round(rate, 4),
                "measured_at": _iso(entry["measured_at"]),
                "evidence": json.loads(entry["evidence_json"]),
            })
        if comparison_scores:
            rates = [entry["mismatch_count"] / entry["sample_count"] for entry in latest_comparisons.values()]
            small_sample = any(entry["sample_count"] < 10 for entry in latest_comparisons.values())
            max_rate = max(rates)
            accuracy_status = ("warning" if small_sample else "fail" if max_rate > 0.05
                               else "warning" if max_rate > 0.01 else "pass")
            dims["accuracy"] = {"status": accuracy_status,
                                "score": round(sum(comparison_scores) / len(comparison_scores), 2),
                                "evidence": comparison_evidence}
        else:
            dims["accuracy"]["evidence"].append({
                "manifest_quality_status": quality or "missing",
                "reason": "single-source quality validation is not independent accuracy evidence",
            })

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
        dataset_pit_findings = [finding for finding in pit_findings
                                if finding["dataset_name"] == dataset_name and finding["checked_at"] <= now]
        latest_pit = {}
        for finding in dataset_pit_findings:
            key = finding["finding_type"]
            if key not in latest_pit or finding["checked_at"] > latest_pit[key]["checked_at"]:
                latest_pit[key] = finding
        pit_risk = {
            "status": ("fail" if any(f["severity"] in {"error", "critical"} and f["finding_count"] > 0
                                     for f in latest_pit.values()) else
                       "warning" if any(f["severity"] == "warning" and f["finding_count"] > 0
                                        for f in latest_pit.values()) else
                       "pass" if latest_pit and all(f["finding_count"] == 0 for f in latest_pit.values())
                       else "unknown"),
            "findings": [{"finding_type": f["finding_type"], "severity": f["severity"],
                          "finding_count": f["finding_count"], "checked_at": _iso(f["checked_at"]),
                          "evidence": json.loads(f["evidence_json"])} for f in latest_pit.values()],
            "note": "PIT status requires explicit audit evidence; missing evidence remains unknown.",
        }
        membership_comparisons = [entry for entry in comparison_evidence
                                  if entry["comparison_type"] in {"industry_membership", "concept_membership"}]
        if pit_risk["status"] == "fail":
            status = "fail"
        elif pit_risk["status"] == "warning" and status not in {"fail"}:
            status = "warning"
        dataset_reports.append({
            "dataset_name": item["dataset_name"], "layer": item["layer"],
            "status": status, "score": round(score, 2) if score is not None else None,
            "assessed_dimensions": len(assessed), "dimensions": dims,
            "manifest_id": manifest_id, "dataset_version": item.get("latest_version"),
            "source_id": source_id, "row_count": row_count,
            "pit_risk": pit_risk, "membership_reconciliation": membership_comparisons,
            "data_range": {"min_date": _iso(item.get("min_date")), "max_date": _iso(max_date)},
        })

    validation_evidence_rows = (catalog.real_data_validation_evidence()
                               if hasattr(catalog, "real_data_validation_evidence") else [])
    validation_evidence_records = [{
        **entry, "tested_at": _iso(entry["tested_at"]),
        "scope": json.loads(entry["scope_json"]),
        "levels": json.loads(entry["levels_json"]),
        "evidence": json.loads(entry["evidence_json"]),
        "issues": json.loads(entry["issues_json"]),
        "artifact_integrity_status": json.loads(entry["evidence_json"]).get(
            "artifact_integrity_verification", {}).get("status", "missing"),
        "manifest_status": json.loads(entry["evidence_json"]).get(
            "artifact_manifest_verification", {}).get("status", "missing"),
    } for entry in validation_evidence_rows]
    integrity_statuses = [entry["artifact_integrity_status"] for entry in validation_evidence_records]
    manifest_statuses = [entry["manifest_status"] for entry in validation_evidence_records]
    evidence_integrity_summary = {
        "evidence_count": len(validation_evidence_records),
        "artifact_integrity_verified_count": integrity_statuses.count("verified"),
        "artifact_integrity_legacy_unverified_count": integrity_statuses.count("legacy_unverified"),
        "artifact_integrity_missing_count": integrity_statuses.count("missing"),
        "manifest_verified_count": manifest_statuses.count("verified"),
        "manifest_legacy_unverified_count": manifest_statuses.count("legacy_unverified"),
        "manifest_missing_count": manifest_statuses.count("missing"),
    }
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
        "report_schema_version": "1.3.0",
        "generated_at": now.isoformat(),
        "assessment_scope": "metadata_catalog_plus_real_data_validation_ledger",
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
        "critical_findings": critical_findings + [
            {"dataset_name": item["dataset_name"], "dimension": "pit_risk",
             "status": item["pit_risk"]["status"], "evidence": item["pit_risk"]["findings"]}
            for item in dataset_reports if item.get("pit_risk", {}).get("status") in {"warning", "fail"}
        ],
        "pit_risk_summary": {
            "dataset_count_with_findings": sum(1 for item in dataset_reports
                                               if item.get("pit_risk", {}).get("status") in {"warning", "fail"}),
            "unknown_dataset_count": sum(1 for item in dataset_reports
                                         if item.get("pit_risk", {}).get("status") == "unknown"),
        },
        "membership_reconciliation": [
            {"dataset_name": item["dataset_name"], **comparison}
            for item in dataset_reports for comparison in item.get("membership_reconciliation", [])
        ],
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
            "PIT risk is assessed only from explicit recorded audit findings; missing audit evidence remains unknown.",
            "Unknown dimensions are excluded from scores and remain visible as unknown.",
        ],
        "sources": [{
            "source_id": s["source_id"], "registry_status": s["status"],
            "measured_attempt_count": int(s.get("measured_attempt_count") or 0),
            "success_count": int(s.get("success_count") or 0),
            "failure_count": int(s.get("failure_count") or 0),
            "reused_count": int(s.get("reused_count") or 0),
            "retry_count": int(s.get("retry_count") or 0),
            "runtime_reliability": (
                round(int(s.get("success_count") or 0) /
                      int(s.get("measured_attempt_count") or 1), 4)
                if int(s.get("measured_attempt_count") or 0) else "unknown"
            ),
            "last_success_at": _iso(s.get("last_success_at")),
            "last_failure_at": _iso(s.get("last_failure_at")),
        } for s in inventory["sources"]],
        "datasets": dataset_reports,
        "collection_runs": [{**run, **{key: _iso(run.get(key)) for key in
                             ("last_attempt_at", "last_success_at", "last_failure_at")}}
                           for run in inventory.get("dataset_runs", [])],
        "collection_attempts": [{**attempt, **{key: _iso(attempt.get(key)) for key in
                                  ("started_at", "finished_at", "data_min_date", "data_max_date")}}
                                for attempt in inventory.get("collection_attempts", [])],
        "real_data_validation": ({**validation_ledger,
                                  "status": "ledger_imported_not_independently_verified",
                                  "evidence_count": len(validation_evidence_records),
                                  "evidence_integrity_summary": evidence_integrity_summary,
                                  "evidence_records": validation_evidence_records,
                                  "note": "RT statuses are copied from the authoritative ledger; evidence links do not upgrade them automatically."
                                  } if validation_ledger is not None else {
                                      "ledger": "docs/real-data-validation-plan.md",
                                      "status": "not_loaded",
                                      "evidence_count": len(validation_evidence_records),
                                      "evidence_integrity_summary": evidence_integrity_summary,
                                      "evidence_records": validation_evidence_records,
                                      "note": "No RT item is upgraded by this report."
                                  }),
    }


def compare_membership_snapshots(
    left_rows: list[dict[str, Any]],
    right_rows: list[dict[str, Any]],
    *,
    left_source: str,
    right_source: str,
    category_field: str,
    member_field: str = "member_code",
) -> dict[str, Any]:
    """Compare bounded industry/concept snapshots only on identical taxonomy/version/date scopes."""
    if category_field not in {"industry_code", "concept_code"}:
        raise ValueError("category_field must be industry_code or concept_code")
    if not left_source.strip() or not right_source.strip() or left_source == right_source:
        raise ValueError("two distinct source identifiers are required")
    scope_fields = ("taxonomy", "taxonomy_version", category_field, "snapshot_date")
    def grouped(rows: list[dict[str, Any]]) -> dict[tuple, set[str]]:
        output: dict[tuple, set[str]] = {}
        for index, row in enumerate(rows):
            missing = [key for key in (*scope_fields, member_field) if row.get(key) is None]
            if missing:
                raise ValueError(f"membership row {index} missing fields: {missing}")
            scope = tuple(row[key] for key in scope_fields)
            output.setdefault(scope, set())
            member = str(row[member_field]).strip()
            if not member:
                raise ValueError(f"membership row {index} has empty member")
            if member in output[scope]:
                raise ValueError(f"duplicate membership member in scope {scope}: {member}")
            output[scope].add(member)
        return output
    left, right = grouped(left_rows), grouped(right_rows)
    common = sorted(set(left) & set(right), key=lambda item: tuple(map(str, item)))
    per_scope = []
    total_union = total_diff = 0
    for scope in common:
        union = left[scope] | right[scope]
        diff = left[scope] ^ right[scope]
        total_union += len(union)
        total_diff += len(diff)
        per_scope.append({
            "taxonomy": scope[0], "taxonomy_version": scope[1],
            category_field: scope[2], "snapshot_date": _iso(scope[3]),
            "left_member_count": len(left[scope]), "right_member_count": len(right[scope]),
            "symmetric_difference_count": len(diff),
            "mismatch_rate": round(len(diff) / len(union), 6) if union else 0.0,
            "left_only_sample": sorted(left[scope] - right[scope])[:10],
            "right_only_sample": sorted(right[scope] - left[scope])[:10],
        })
    unmatched = set(left) ^ set(right)
    for scope in unmatched:
        members = left.get(scope, right.get(scope, set()))
        total_union += len(members)
        total_diff += len(members)
    return {
        "left_source": left_source, "right_source": right_source,
        "category_field": category_field, "compared_scope_count": len(common),
        "left_scope_count": len(left), "right_scope_count": len(right),
        "unmatched_scope_count": len(unmatched),
        "union_member_count": total_union, "symmetric_difference_count": total_diff,
        "mismatch_rate": round(total_diff / total_union, 6) if total_union else None,
        "status": "unknown" if not left and not right else "measured",
        "scopes": per_scope,
    }


def record_membership_snapshot_comparison(
    catalog: Any,
    *,
    dataset_name: str,
    left_rows: list[dict[str, Any]],
    right_rows: list[dict[str, Any]],
    left_source: str,
    right_source: str,
    category_field: str,
    measured_at: datetime,
) -> dict[str, Any]:
    """Persist a bounded membership reconciliation as an explicit health comparison."""
    result = compare_membership_snapshots(
        left_rows, right_rows, left_source=left_source, right_source=right_source,
        category_field=category_field,
    )
    if result["status"] == "unknown":
        return result
    catalog.record_health_comparison(
        dataset_name=dataset_name,
        comparison_type="industry_membership" if category_field == "industry_code" else "concept_membership",
        left_source=left_source, right_source=right_source,
        sample_count=max(result["union_member_count"], 1),
        mismatch_count=result["symmetric_difference_count"],
        measured_at=measured_at, evidence=result,
    )
    return result


def audit_pit_records(
    records: list[dict[str, Any]],
    *,
    as_of_date: date,
    knowledge_cutoff: datetime,
) -> dict[str, Any]:
    """Audit supplied bounded PIT rows without fetching or scanning external datasets."""
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be datetime.date")
    if knowledge_cutoff.tzinfo is None or knowledge_cutoff.utcoffset() is None:
        raise ValueError("knowledge_cutoff must be timezone-aware")
    cutoff = knowledge_cutoff.astimezone(timezone.utc)
    counts = {
        "missing_availability_timestamp": 0, "future_information": 0,
        "snapshot_only_in_effective_query": 0, "invalid_effective_interval": 0,
        "overlapping_effective_intervals": 0,
    }
    examples: dict[str, list[dict[str, Any]]] = {key: [] for key in counts}
    eligible = 0
    interval_groups: dict[tuple, list[tuple[date, date | None, int]]] = {}
    for index, row in enumerate(records):
        if not isinstance(row, dict):
            raise TypeError("PIT records must be dictionaries")
        available = row.get("available_at")
        if available is None:
            key = "missing_availability_timestamp"
            counts[key] += 1
            if len(examples[key]) < 10:
                examples[key].append({"row_index": index, "record_id": row.get("record_id")})
        elif not isinstance(available, datetime) or available.tzinfo is None or available.utcoffset() is None:
            raise ValueError(f"row {index} available_at must be timezone-aware datetime")
        elif available.astimezone(timezone.utc) > cutoff:
            key = "future_information"
            counts[key] += 1
            if len(examples[key]) < 10:
                examples[key].append({"row_index": index, "record_id": row.get("record_id"),
                                      "available_at": available.isoformat()})
        elif row.get("temporal_precision") == "snapshot_only":
            key = "snapshot_only_in_effective_query"
            counts[key] += 1
            if len(examples[key]) < 10:
                examples[key].append({"row_index": index, "record_id": row.get("record_id")})
        else:
            start, end = row.get("valid_from"), row.get("valid_to")
            if row.get("temporal_precision") == "effective_interval":
                if type(start) is not date or (end is not None and type(end) is not date) or (
                    end is not None and end <= start
                ):
                    key = "invalid_effective_interval"
                    counts[key] += 1
                    if len(examples[key]) < 10:
                        examples[key].append({"row_index": index, "record_id": row.get("record_id"),
                                              "valid_from": _iso(start), "valid_to": _iso(end)})
                    continue
                identity = tuple(row.get(key) for key in
                                 ("taxonomy", "taxonomy_version", "industry_code", "concept_code", "member_code"))
                interval_groups.setdefault(identity, []).append((start, end, index))
                if start <= as_of_date and (end is None or as_of_date < end):
                    eligible += 1
            else:
                eligible += 1
    for identity, intervals in interval_groups.items():
        ordered = sorted(intervals, key=lambda item: item[0])
        active_end = None
        active_index = None
        for start, end, row_index in ordered:
            if active_index is not None and (active_end is None or start < active_end):
                key = "overlapping_effective_intervals"
                counts[key] += 1
                if len(examples[key]) < 10:
                    examples[key].append({"identity": list(identity), "left_row_index": active_index,
                                          "right_row_index": row_index})
                if active_end is None or (end is not None and end > active_end):
                    active_end, active_index = end, row_index
            else:
                active_end, active_index = end, row_index
    return {
        "as_of_date": as_of_date.isoformat(), "knowledge_cutoff": cutoff.isoformat(),
        "input_count": len(records), "eligible_count": eligible,
        "excluded_count": len(records) - eligible, "finding_counts": counts,
        "findings": [{"finding_type": key, "finding_count": count,
                      "severity": "error" if key in {"future_information",
                                                       "snapshot_only_in_effective_query",
                                                       "invalid_effective_interval",
                                                       "overlapping_effective_intervals"} and count else
                                  "warning" if count else "info",
                      "examples": examples[key]}
                     for key, count in counts.items()],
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
