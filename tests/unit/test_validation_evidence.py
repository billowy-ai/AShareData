from datetime import datetime, timezone

import pytest

from ashare_data.metadata import MetadataCatalog
from ashare_data.real_data_validation import parse_real_data_validation_ledger
from ashare_data.validation_evidence import register_validation_evidence


def _ledger():
    return parse_real_data_validation_ledger(
        "| RT-018 | AKShare bars | 600000.SH | L1-L2 | 未验证 |"
    )


def _payload():
    return {"evidence_records": [{
        "test_id": "RT-018",
        "tested_at": "2026-12-19T10:00:00+08:00",
        "provider": "akshare",
        "api": "stock_zh_a_hist_em",
        "provider_version": "1.2.3",
        "branch": "future",
        "commit": "a" * 40,
        "scope": {"securities": ["600000.SH"], "date_from": "2026-12-01",
                  "date_to": "2026-12-18", "max_rows": 20},
        "levels": {"L1": "passed", "L2": "partial", "L3": "not_tested", "L4": "not_tested"},
        "evidence": {"raw": "data/raw/akshare/sample.jsonl", "report": "reports/RT-018.json",
                     "manifest_id": "manifest-1", "run_id": "run-1",
                     "independent_references": [{
                         "source": "exchange", "reference": "official sample",
                         "method": "compare raw field values",
                         "checked_at": "2026-12-19T10:00:00+08:00", "sample_count": 1,
                     }]},
        "issues": ["historical coverage not checked"],
        "notes": "bounded single-security sample",
    }]}



def _write_manifest(record, bundle):
    import hashlib
    import json

    evidence = record["evidence"]
    manifest = {
        "manifest_schema_version": "1.0.0",
        "test_id": record["test_id"],
        "run_id": evidence["run_id"],
        "provider": record["provider"],
        "api": record["api"],
        "branch": record["branch"],
        "commit": record["commit"],
        "tested_at": record["tested_at"],
        "scope": record["scope"],
        "artifacts": evidence["artifact_integrity"]["artifacts"],
    }
    path = bundle / "manifest.json"
    raw = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    evidence.update(manifest_path=str(path.resolve()), manifest_id=digest, manifest_sha256=digest,
                    manifest_required=True)


def test_import_evidence_is_linked_to_rt_without_changing_ledger_status(tmp_path):
    with MetadataCatalog(tmp_path / "evidence.duckdb") as catalog:
        result = register_validation_evidence(catalog, _payload(), _ledger())
        second_result = register_validation_evidence(catalog, _payload(), _ledger())
        rows = catalog.real_data_validation_evidence()
    assert result == {"registered_evidence_count": 1, "ledger_item_count": 1}
    assert second_result == result
    assert len(rows) == 1
    assert rows[0]["test_id"] == "RT-018"
    assert rows[0]["branch"] == "future"
    assert rows[0]["commit_sha"] == "a" * 40
    assert "raw" in rows[0]["evidence_json"]
    assert _ledger()["items"][0]["status"] == "not_tested"


@pytest.mark.parametrize("mutate, message", [
    (lambda p: p["evidence_records"][0].update(test_id="RT-999"), "unknown RT"),
    (lambda p: p["evidence_records"][0]["scope"].pop("max_rows"), "bounded scope"),
    (lambda p: p["evidence_records"][0].update(commit="not-a-sha"), "Git SHA"),
    (lambda p: p["evidence_records"][0].update(api_key="secret"), "credential"),
    (lambda p: p["evidence_records"][0].update(evidence={"report": "x"}), "raw/manifest"),
])
def test_import_evidence_rejects_unsafe_or_incomplete_records(tmp_path, mutate, message):
    payload = _payload()
    mutate(payload)
    with MetadataCatalog(tmp_path / "invalid-evidence.duckdb") as catalog:
        with pytest.raises(ValueError, match=message):
            register_validation_evidence(catalog, payload, _ledger())



def test_health_report_exposes_evidence_without_promoting_ledger_status(tmp_path):
    from ashare_data.health import analyze_data_health

    ledger = _ledger()
    with MetadataCatalog(tmp_path / "health-evidence.duckdb") as catalog:
        register_validation_evidence(catalog, _payload(), ledger)
        report = analyze_data_health(catalog, validation_ledger=ledger)
    section = report["real_data_validation"]
    assert section["evidence_count"] == 1
    assert section["evidence_records"][0]["test_id"] == "RT-018"
    assert section["evidence_records"][0]["artifact_integrity_status"] == "legacy_unverified"
    assert section["evidence_records"][0]["manifest_status"] == "legacy_unverified"
    assert section["evidence_integrity_summary"]["artifact_integrity_legacy_unverified_count"] == 1
    assert section["evidence_integrity_summary"]["manifest_legacy_unverified_count"] == 1
    assert report["report_schema_version"] == "1.3.0"
    assert ledger["items"][0]["status"] == "not_tested"



def test_l3_and_l4_claims_require_coverage_and_business_evidence(tmp_path):
    from copy import deepcopy

    payload = _payload()
    record = payload["evidence_records"][0]
    record["levels"] = {"L1": "passed", "L2": "not_tested", "L3": "passed", "L4": "passed"}
    record["evidence"]["coverage"] = {
        "expected_count": 10, "observed_count": 10,
        "denominator_reference": "official-universe",
        "numerator_reference": "normalized-manifest",
        "measured_at": "2026-12-19T10:00:00+08:00",
    }
    record["evidence"]["business_checks"] = [{
        "check_id": "event-date-order", "result": "passed",
        "reference": "official-announcement-sample", "ruleset_version": "1.0.0",
    }]
    with MetadataCatalog(tmp_path / "l3-l4-valid.duckdb") as catalog:
        assert register_validation_evidence(catalog, payload, _ledger())["registered_evidence_count"] == 1

    for key, message in (("coverage", "L3 result requires coverage"),
                         ("business_checks", "L4 result requires business_checks")):
        invalid = deepcopy(payload)
        invalid["evidence_records"][0]["evidence"].pop(key)
        with MetadataCatalog(tmp_path / f"missing-{key}.duckdb") as catalog:
            with pytest.raises(ValueError, match=message):
                register_validation_evidence(catalog, invalid, _ledger())


def test_l2_claim_requires_independent_reference(tmp_path):
    payload = _payload()
    payload["evidence_records"][0]["evidence"].pop("independent_references")
    with MetadataCatalog(tmp_path / "l2-no-reference.duckdb") as catalog:
        with pytest.raises(ValueError, match="L2 result requires independent_references"):
            register_validation_evidence(catalog, payload, _ledger())


def test_l3_coverage_rejects_observation_above_denominator(tmp_path):
    payload = _payload()
    record = payload["evidence_records"][0]
    record["levels"] = {"L1": "passed", "L2": "not_tested", "L3": "passed"}
    record["evidence"]["coverage"] = {
        "expected_count": 10, "observed_count": 11,
        "denominator_reference": "official-universe",
        "numerator_reference": "normalized-manifest",
        "measured_at": "2026-12-19T10:00:00+08:00",
    }
    with MetadataCatalog(tmp_path / "l3-overcount.duckdb") as catalog:
        with pytest.raises(ValueError, match="coverage counts are invalid"):
            register_validation_evidence(catalog, payload, _ledger())


def test_import_verifies_all_hashed_artifacts_before_catalog_write(tmp_path):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    evidence_dir = tmp_path / "bundle"
    evidence_dir.mkdir()
    files = {"raw": b'{"raw":1}\n', "normalized": b'{"normalized":1}\n',
             "report": b'{"status":"ok"}\n'}
    integrity = {"algorithm": "sha256", "artifacts": {}}
    for name, content in files.items():
        filename = "report.json" if name == "report" else f"{name}.jsonl"
        artifact_path = evidence_dir / filename
        artifact_path.write_bytes(content)
        integrity["artifacts"][name] = {
            "path": str(artifact_path.resolve()),
            "sha256": hashlib.sha256(content).hexdigest(),
            "size_bytes": len(content),
        }
    record["evidence"]["raw"] = integrity["artifacts"]["raw"]["path"]
    record["evidence"]["report"] = integrity["artifacts"]["report"]["path"]
    record["evidence"]["artifact_integrity"] = integrity
    _write_manifest(record, evidence_dir)
    with MetadataCatalog(tmp_path / "integrity.duckdb") as catalog:
        result = register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=evidence_dir)
        second_result = register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=evidence_dir)
        rows = catalog.real_data_validation_evidence()
    assert result["registered_evidence_count"] == 1
    assert second_result == result
    assert '"status": "verified"' in rows[0]["evidence_json"]
    assert '"artifact_manifest_verification": {"manifest_id":' in rows[0]["evidence_json"]


@pytest.mark.parametrize("damage, message", [
    ("tamper", "SHA-256 mismatch"),
    ("missing", "artifact file is missing"),
    ("size", "artifact size mismatch"),
    ("path", "does not match evidence reference"),
])
def test_import_rejects_tampered_missing_or_mismatched_artifacts(tmp_path, damage, message):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    files = {"raw": b"raw-data", "normalized": b"normalized-data", "report": b"report-data"}
    integrity = {"algorithm": "sha256", "artifacts": {}}
    for name, content in files.items():
        filename = "report.json" if name == "report" else f"{name}.jsonl"
        artifact_path = bundle / filename
        artifact_path.write_bytes(content)
        integrity["artifacts"][name] = {"path": str(artifact_path.resolve()),
            "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)}
    record["evidence"]["raw"] = integrity["artifacts"]["raw"]["path"]
    record["evidence"]["report"] = integrity["artifacts"]["report"]["path"]
    record["evidence"]["artifact_integrity"] = integrity
    _write_manifest(record, bundle)
    if damage == "tamper":
        (bundle / "raw.jsonl").write_bytes(b"RAW-DATA")
    elif damage == "missing":
        (bundle / "normalized.jsonl").unlink()
    elif damage == "size":
        integrity["artifacts"]["raw"]["size_bytes"] += 1
    else:
        record["evidence"]["raw"] = str(bundle / "other.jsonl")
    with MetadataCatalog(tmp_path / f"{damage}.duckdb") as catalog:
        with pytest.raises(ValueError, match=message):
            register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=bundle)


def test_legacy_evidence_without_hashes_is_imported_as_unverified(tmp_path):
    with MetadataCatalog(tmp_path / "legacy.duckdb") as catalog:
        register_validation_evidence(catalog, _payload(), _ledger())
        rows = catalog.real_data_validation_evidence()
    assert '"status": "legacy_unverified"' in rows[0]["evidence_json"]


def test_hashed_import_requires_explicit_evidence_base_dir(tmp_path):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    artifacts = {}
    for name, data in {"raw": b"r", "normalized": b"n", "report": b"{}"}.items():
        path = bundle / f"{name}.json"
        path.write_bytes(data)
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
    record["evidence"].update(raw=artifacts["raw"]["path"], report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    with MetadataCatalog(tmp_path / "no-base.duckdb") as catalog:
        with pytest.raises(ValueError, match="requires evidence_base_dir"):
            register_validation_evidence(catalog, payload, _ledger())


def test_import_rejects_artifact_outside_bundle_root(tmp_path):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_bytes(b"outside")
    artifacts = {}
    for name, path in {"raw": outside, "normalized": bundle / "normalized.json", "report": bundle / "report.json"}.items():
        if name != "raw":
            path.write_bytes(name.encode())
        data = path.read_bytes()
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
    record["evidence"].update(raw=str(outside.resolve()), report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    _write_manifest(record, bundle)
    with MetadataCatalog(tmp_path / "escape.duckdb") as catalog:
        with pytest.raises(ValueError, match="escapes evidence base directory"):
            register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=bundle)



def test_import_rejects_manifest_identity_mismatch(tmp_path):
    import json
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "manifest-mismatch"
    bundle.mkdir()
    artifacts = {}
    for name, content in {"raw": b"raw", "normalized": b"normalized", "report": b"report"}.items():
        path = bundle / f"{name}.json"
        path.write_bytes(content)
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(content).hexdigest(),
                           "size_bytes": len(content)}
    record["evidence"].update(raw=artifacts["raw"]["path"], report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    _write_manifest(record, bundle)
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["commit"] = "b" * 40
    raw = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    manifest_path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    record["evidence"].update(manifest_id=digest, manifest_sha256=digest)
    with MetadataCatalog(tmp_path / "manifest-mismatch.duckdb") as catalog:
        with pytest.raises(ValueError, match="manifest commit does not match"):
            register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=bundle)



@pytest.mark.parametrize("damage, message", [
    ("missing", "requires manifest_path"),
    ("escape", "manifest path escapes evidence base directory"),
    ("tamper", "manifest SHA-256 mismatch"),
])
def test_import_rejects_missing_escaped_or_tampered_manifest(tmp_path, damage, message):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "manifest-bundle"
    bundle.mkdir()
    artifacts = {}
    for name, content in {"raw": b"raw", "normalized": b"normalized", "report": b"report"}.items():
        path = bundle / f"{name}.json"
        path.write_bytes(content)
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(content).hexdigest(),
                           "size_bytes": len(content)}
    record["evidence"].update(raw=artifacts["raw"]["path"], report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    _write_manifest(record, bundle)
    if damage == "missing":
        record["evidence"].pop("manifest_path")
    elif damage == "escape":
        record["evidence"]["manifest_path"] = str((tmp_path / "outside-manifest.json").resolve())
    else:
        with (bundle / "manifest.json").open("ab") as handle:
            handle.write(b" ")
    with MetadataCatalog(tmp_path / f"manifest-{damage}.duckdb") as catalog:
        with pytest.raises(ValueError, match=message):
            register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=bundle)



def test_pre_manifest_hashed_evidence_remains_importable_as_manifest_legacy(tmp_path):
    import hashlib

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "pre-manifest"
    bundle.mkdir()
    artifacts = {}
    for name, content in {"raw": b"raw", "normalized": b"normalized", "report": b"report"}.items():
        path = bundle / f"{name}.json"
        path.write_bytes(content)
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(content).hexdigest(),
                           "size_bytes": len(content)}
    record["evidence"].update(raw=artifacts["raw"]["path"], report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    with MetadataCatalog(tmp_path / "pre-manifest.duckdb") as catalog:
        register_validation_evidence(catalog, payload, _ledger(), evidence_base_dir=bundle)
        rows = catalog.real_data_validation_evidence()
    assert '"artifact_integrity_verification": {"status": "verified"' in rows[0]["evidence_json"]
    assert '"artifact_manifest_verification": {"status": "legacy_unverified"' in rows[0]["evidence_json"]



def test_health_report_summarizes_verified_manifest_evidence(tmp_path):
    import hashlib
    from ashare_data.health import analyze_data_health

    payload = _payload()
    record = payload["evidence_records"][0]
    bundle = tmp_path / "health-manifest"
    bundle.mkdir()
    artifacts = {}
    for name, content in {"raw": b"raw", "normalized": b"normalized", "report": b"report"}.items():
        path = bundle / f"{name}.json"
        path.write_bytes(content)
        artifacts[name] = {"path": str(path.resolve()), "sha256": hashlib.sha256(content).hexdigest(),
                           "size_bytes": len(content)}
    record["evidence"].update(raw=artifacts["raw"]["path"], report=artifacts["report"]["path"],
                              artifact_integrity={"algorithm": "sha256", "artifacts": artifacts})
    _write_manifest(record, bundle)
    ledger = _ledger()
    with MetadataCatalog(tmp_path / "health-manifest.duckdb") as catalog:
        register_validation_evidence(catalog, payload, ledger, evidence_base_dir=bundle)
        report = analyze_data_health(catalog, validation_ledger=ledger)
    section = report["real_data_validation"]
    assert section["evidence_integrity_summary"]["artifact_integrity_verified_count"] == 1
    assert section["evidence_integrity_summary"]["manifest_verified_count"] == 1
    assert section["evidence_records"][0]["artifact_integrity_status"] == "verified"
    assert section["evidence_records"][0]["manifest_status"] == "verified"
    assert ledger["items"][0]["status"] == "not_tested"



def test_evidence_cli_bundle_root_defaults_to_input_parent_and_honors_override(tmp_path):
    from ashare_data.validation_evidence import resolve_evidence_base_dir

    package = tmp_path / "bundle"
    package.mkdir()
    evidence_file = package / "evidence.json"
    evidence_file.write_text("{}", encoding="utf-8")
    override = tmp_path / "explicit-root"
    override.mkdir()
    assert resolve_evidence_base_dir(evidence_file) == package.resolve()
    assert resolve_evidence_base_dir(evidence_file, override) == override.resolve()
