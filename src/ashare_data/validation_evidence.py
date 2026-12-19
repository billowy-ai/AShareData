"""Import bounded real-data validation evidence references without changing RT statuses."""
from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path
from datetime import datetime
from typing import Any

LEVEL_STATUSES = {"passed", "partial", "failed", "not_tested", "environment_limited", "not_applicable"}
COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
SENSITIVE_KEYS = {"token", "password", "secret", "api_key", "authorization"}


def _contains_sensitive_key(value: Any) -> bool:
    if isinstance(value, dict):
        return any(str(key).lower() in SENSITIVE_KEYS or _contains_sensitive_key(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_sensitive_key(item) for item in value)
    return False


def _require_independent_references(test_id: str, evidence: dict[str, Any]) -> None:
    references = evidence.get("independent_references")
    if not isinstance(references, list) or not references:
        raise ValueError(f"{test_id} L2 result requires independent_references")
    for item in references:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key].strip()
            for key in ("source", "reference", "method", "checked_at")
        ):
            raise ValueError(f"{test_id} independent reference requires source/reference/method/checked_at")
        try:
            checked_at = datetime.fromisoformat(item["checked_at"])
        except ValueError as exc:
            raise ValueError(f"{test_id} independent reference checked_at must be ISO-8601") from exc
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ValueError(f"{test_id} independent reference checked_at must include timezone")
        count = item.get("sample_count")
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError(f"{test_id} independent reference sample_count must be positive")


def _require_coverage_evidence(test_id: str, evidence: dict[str, Any]) -> None:
    coverage = evidence.get("coverage")
    if not isinstance(coverage, dict):
        raise ValueError(f"{test_id} L3 result requires coverage evidence")
    expected, observed = coverage.get("expected_count"), coverage.get("observed_count")
    if (isinstance(expected, bool) or not isinstance(expected, int) or expected <= 0 or
            isinstance(observed, bool) or not isinstance(observed, int) or
            not 0 <= observed <= expected):
        raise ValueError(f"{test_id} L3 coverage counts are invalid")
    if not all(isinstance(coverage.get(key), str) and coverage[key].strip()
               for key in ("denominator_reference", "numerator_reference", "measured_at")):
        raise ValueError(f"{test_id} L3 coverage requires denominator/numerator references and measured_at")
    try:
        measured_at = datetime.fromisoformat(coverage["measured_at"])
    except ValueError as exc:
        raise ValueError(f"{test_id} L3 measured_at must be ISO-8601") from exc
    if measured_at.tzinfo is None or measured_at.utcoffset() is None:
        raise ValueError(f"{test_id} L3 measured_at must include timezone")


def _require_business_checks(test_id: str, evidence: dict[str, Any]) -> None:
    checks = evidence.get("business_checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"{test_id} L4 result requires business_checks")
    for check in checks:
        if not isinstance(check, dict) or not all(
            isinstance(check.get(key), str) and check[key].strip()
            for key in ("check_id", "result", "reference", "ruleset_version")
        ):
            raise ValueError(f"{test_id} L4 business check requires check_id/result/reference/ruleset_version")


def resolve_evidence_base_dir(input_path: str | Path, configured: str | Path | None = None) -> Path:
    """Resolve the package root; default to the directory containing evidence.json."""
    return Path(configured).resolve() if configured is not None else Path(input_path).resolve().parent


def verify_artifact_integrity(evidence: dict[str, Any], *, base_dir: str | Path | None = None) -> dict[str, Any]:
    """Verify declared evidence files before import; legacy packages remain explicitly unverified."""
    integrity = evidence.get("artifact_integrity")
    if integrity is None:
        return {"status": "legacy_unverified", "verified_count": 0}
    if not isinstance(integrity, dict) or integrity.get("algorithm") != "sha256":
        raise ValueError("artifact_integrity must declare sha256")
    artifacts = integrity.get("artifacts")
    required = {"raw", "normalized", "report"}
    if not isinstance(artifacts, dict) or set(artifacts) != required:
        raise ValueError("artifact_integrity must contain raw, normalized and report")
    root = Path(base_dir).resolve() if base_dir is not None else None
    refs = {"raw": evidence.get("raw"), "report": evidence.get("report")}
    verified = 0
    for name in sorted(required):
        item = artifacts[name]
        if not isinstance(item, dict):
            raise ValueError(f"{name} artifact integrity entry must be an object")
        path_value, expected_hash, expected_size = item.get("path"), item.get("sha256"), item.get("size_bytes")
        if not isinstance(path_value, str) or not path_value.strip():
            raise ValueError(f"{name} artifact path is missing")
        if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
            raise ValueError(f"{name} artifact SHA-256 is invalid")
        if isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size < 0:
            raise ValueError(f"{name} artifact size_bytes is invalid")
        path = Path(path_value).resolve()
        if root is not None and not path.is_relative_to(root):
            raise ValueError(f"{name} artifact path escapes evidence base directory")
        if name in refs and refs[name] and Path(str(refs[name])).resolve() != path:
            raise ValueError(f"{name} artifact path does not match evidence reference")
        if not path.is_file():
            raise ValueError(f"{name} artifact file is missing")
        payload = path.read_bytes()
        if len(payload) != expected_size:
            raise ValueError(f"{name} artifact size mismatch")
        if sha256(payload).hexdigest() != expected_hash:
            raise ValueError(f"{name} artifact SHA-256 mismatch")
        verified += 1
    return {"status": "verified", "verified_count": verified}


def verify_evidence_manifest(
    record: dict[str, Any], evidence: dict[str, Any], *, base_dir: str | Path | None,
) -> dict[str, Any]:
    """Verify a package manifest and bind it to the RT/provider/run/Git identity."""
    if evidence.get("artifact_integrity") is None:
        return {"status": "legacy_unverified"}
    if not evidence.get("manifest_required") and not evidence.get("manifest_path"):
        # Older D3.7/D3.8 hashed packages predate the manifest contract.
        return {"status": "legacy_unverified"}
    if base_dir is None:
        raise ValueError("hashed evidence manifest requires evidence_base_dir")
    manifest_value = evidence.get("manifest_path")
    expected_digest = evidence.get("manifest_sha256")
    if not isinstance(manifest_value, str) or not manifest_value.strip():
        raise ValueError("hashed evidence requires manifest_path")
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("evidence manifest_sha256 is invalid")
    root = Path(base_dir).resolve()
    manifest_path = Path(manifest_value).resolve()
    if not manifest_path.is_relative_to(root):
        raise ValueError("manifest path escapes evidence base directory")
    if not manifest_path.is_file():
        raise ValueError("evidence manifest file is missing")
    raw = manifest_path.read_bytes()
    actual_digest = sha256(raw).hexdigest()
    if actual_digest != expected_digest:
        raise ValueError("evidence manifest SHA-256 mismatch")
    if evidence.get("manifest_id") != actual_digest:
        raise ValueError("evidence manifest_id does not match manifest SHA-256")
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("evidence manifest is not valid JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("manifest_schema_version") != "1.0.0":
        raise ValueError("unsupported evidence manifest schema version")
    expected_fields = {
        "test_id": record.get("test_id"), "run_id": evidence.get("run_id"),
        "provider": record.get("provider"), "api": record.get("api"),
        "branch": record.get("branch"), "commit": record.get("commit"),
        "tested_at": record.get("tested_at"), "scope": record.get("scope"),
    }
    for key, expected in expected_fields.items():
        if manifest.get(key) != expected:
            raise ValueError(f"evidence manifest {key} does not match evidence record")
    integrity = evidence.get("artifact_integrity")
    if manifest.get("artifacts") != integrity.get("artifacts"):
        raise ValueError("evidence manifest artifacts do not match artifact_integrity")
    return {"status": "verified", "manifest_id": actual_digest,
            "manifest_schema_version": manifest["manifest_schema_version"]}


def register_validation_evidence(
    catalog: Any, payload: dict[str, Any], ledger: dict[str, Any], *,
    evidence_base_dir: str | Path | None = None,
) -> dict[str, int]:
    """Validate and persist evidence packages for known RT IDs; never mutate ledger statuses."""
    known_ids = {item["test_id"] for item in ledger["items"]}
    records = payload.get("evidence_records")
    if not isinstance(records, list) or not records:
        raise ValueError("payload requires a non-empty evidence_records list")
    registered = 0
    for index, record in enumerate(records):
        test_id = record.get("test_id")
        if test_id not in known_ids:
            raise ValueError(f"unknown RT test_id at evidence_records[{index}]: {test_id}")
        tested_at_value = record.get("tested_at")
        if not isinstance(tested_at_value, str):
            raise ValueError(f"{test_id} tested_at must be ISO-8601")
        try:
            tested_at = datetime.fromisoformat(tested_at_value)
        except ValueError as exc:
            raise ValueError(f"{test_id} tested_at must be ISO-8601") from exc
        if tested_at.tzinfo is None or tested_at.utcoffset() is None:
            raise ValueError(f"{test_id} tested_at must include a timezone")
        scope = record.get("scope")
        if not isinstance(scope, dict):
            raise ValueError(f"{test_id} requires an explicit bounded scope")
        limits = [scope.get(key) for key in ("max_rows", "max_requests", "max_items")
                  if key in scope]
        if not limits or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
                             for value in limits):
            raise ValueError(f"{test_id} requires an explicit bounded scope with positive integer limits")
        levels = record.get("levels")
        if not isinstance(levels, dict) or not levels:
            raise ValueError(f"{test_id} requires level results")
        if any(key not in {"L1", "L2", "L3", "L4"} or value not in LEVEL_STATUSES
               for key, value in levels.items()):
            raise ValueError(f"{test_id} contains an invalid L1-L4 result")
        evidence = record.get("evidence")
        if (not isinstance(evidence, dict) or not evidence.get("report") or
                not any(evidence.get(key) for key in ("raw", "manifest_id", "run_id"))):
            raise ValueError(f"{test_id} requires report and raw/manifest_id/run_id references")
        if levels.get("L2") in {"passed", "partial", "failed"}:
            _require_independent_references(test_id, evidence)
        if levels.get("L3") in {"passed", "partial", "failed"}:
            _require_coverage_evidence(test_id, evidence)
        if levels.get("L4") in {"passed", "partial", "failed"}:
            _require_business_checks(test_id, evidence)
        if evidence.get("artifact_integrity") is not None and evidence_base_dir is None:
            raise ValueError(f"{test_id} hashed evidence import requires evidence_base_dir")
        integrity_result = verify_artifact_integrity(evidence, base_dir=evidence_base_dir)
        if _contains_sensitive_key(record):
            raise ValueError(f"{test_id} evidence must not contain credential fields")
        provider, api = record.get("provider"), record.get("api")
        branch, commit_sha = record.get("branch"), record.get("commit")
        if not all(isinstance(value, str) and value.strip()
                   for value in (provider, api, branch, commit_sha)):
            raise ValueError(f"{test_id} requires provider, api, branch and commit")
        if not COMMIT_SHA.fullmatch(commit_sha):
            raise ValueError(f"{test_id} commit must be a hexadecimal Git SHA")
        evidence = dict(evidence)
        evidence["artifact_integrity_verification"] = integrity_result
        evidence["artifact_manifest_verification"] = verify_evidence_manifest(
            record, evidence, base_dir=evidence_base_dir
        )
        catalog.record_real_data_validation_evidence(
            test_id=test_id, tested_at=tested_at, provider=provider, api=api,
            branch=branch, commit_sha=commit_sha, scope=scope, levels=levels,
            evidence=evidence, provider_version=record.get("provider_version"),
            issues=record.get("issues", []), notes=record.get("notes", ""),
        )
        registered += 1
    return {"registered_evidence_count": registered, "ledger_item_count": len(known_ids)}
