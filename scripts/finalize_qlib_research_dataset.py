#!/usr/bin/env python3
"""Validate completed D09 pipeline artifacts and publish a release manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_no_symlink_components(path: Path) -> None:
    """Reject symlinks in every existing component of an evidence path."""
    absolute = Path(os.path.abspath(path))
    for candidate in (absolute, *absolute.parents):
        try:
            if candidate.is_symlink():
                raise ValueError(f"symlink path component is not allowed: {candidate}")
        except OSError as exc:
            raise ValueError(f"cannot inspect evidence path component: {candidate}") from exc


def _package_coverage_audit(run_dir: Path, source_path: Path, expected_sha256: str) -> tuple[Path, dict]:
    """Snapshot external coverage evidence into the portable release directory."""
    source_path = Path(os.path.abspath(source_path))
    _assert_no_symlink_components(source_path)
    if not source_path.is_file() or not expected_sha256 or _sha256(source_path) != expected_sha256:
        raise ValueError("market coverage audit changed since pipeline initialization")

    audits_dir = run_dir / "audits"
    _assert_no_symlink_components(audits_dir)
    audits_dir.mkdir(parents=True, exist_ok=True)
    snapshot = audits_dir / "market-daily-coverage.json"
    _assert_no_symlink_components(snapshot)
    payload = source_path.read_bytes()
    if snapshot.exists():
        if not snapshot.is_file() or snapshot.read_bytes() != payload:
            raise ValueError("packaged market coverage audit snapshot was modified")
    else:
        temporary = audits_dir / ".market-daily-coverage.json.tmp"
        _assert_no_symlink_components(temporary)
        if temporary.exists():
            raise ValueError("stale market coverage audit snapshot temporary file exists")
        temporary.write_bytes(payload)
        temporary.replace(snapshot)
    digest = _sha256(snapshot)
    if digest != expected_sha256:
        raise ValueError("packaged market coverage audit hash does not match source evidence")
    return snapshot, {
        "path": snapshot.relative_to(run_dir).as_posix(),
        "sha256": digest,
        "size_bytes": snapshot.stat().st_size,
        "source_sha256": expected_sha256,
    }


def _read_json(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"required pipeline artifact is missing: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON artifact: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON artifact must contain an object: {path}")
    return value


def _validate_audit_manifest_lineage(audit: dict, label: str) -> None:
    source_ids = audit.get("source_manifest_ids")
    verified = audit.get("catalog_verified_source_manifests")
    verified_ids = ([item.get("manifest_id") for item in verified]
                    if isinstance(verified, list) and all(isinstance(item, dict) for item in verified)
                    else None)
    if not isinstance(source_ids, list) or not source_ids or verified_ids != source_ids:
        raise ValueError(f"{label} audit source Manifest IDs are not fully Catalog-verified")


def _verify_phase_outputs(state: dict, required_phases: list[str], run_dir: Path) -> list[dict]:
    completed = state.get("completed_phases")
    records = state.get("phase_records")
    if not isinstance(completed, list) or not isinstance(records, dict):
        raise ValueError("pipeline state is malformed")
    missing = [phase for phase in required_phases if phase not in completed]
    if missing:
        raise ValueError("cannot finalize; incomplete phases: " + ", ".join(missing))

    artifacts = []
    for phase in required_phases:
        record = records.get(phase)
        if not isinstance(record, dict) or not isinstance(record.get("outputs"), dict):
            raise ValueError(f"pipeline state has no output record for phase: {phase}")
        if not record["outputs"]:
            raise ValueError(f"pipeline phase has no recorded outputs: {phase}")
        for label, item in record["outputs"].items():
            candidate = Path(item.get("path", ""))
            _assert_no_symlink_components(candidate)
            path = candidate.resolve()
            expected = item.get("sha256")
            try:
                path.relative_to(run_dir.resolve())
            except ValueError as exc:
                raise ValueError(f"phase output escapes the run directory: {phase}/{label}") from exc
            if not path.is_file() or not expected or _sha256(path) != expected:
                raise ValueError(f"phase output integrity check failed: {phase}/{label}")
            artifacts.append({
                "phase": phase,
                "label": label,
                "path": path.relative_to(run_dir.resolve()).as_posix(),
                "sha256": expected,
                "size_bytes": path.stat().st_size,
            })
    return artifacts


def build_release_manifest(run_dir: Path, state_path: Path, output_path: Path) -> dict:
    run_dir = run_dir.resolve()
    state_path = state_path.resolve()
    output_path = output_path.resolve()
    for label, candidate in (("state", state_path), ("release manifest", output_path)):
        try:
            candidate.relative_to(run_dir)
        except ValueError as exc:
            raise ValueError(f"{label} path must be inside the run directory") from exc
    state = _read_json(state_path)
    config = state.get("input_config")
    if not isinstance(config, dict):
        raise ValueError("pipeline state is missing input_config")

    required = ["plan", "prepare", "lifecycle-audit"]
    if config.get("price_mode") == "qfq":
        required.append("adjustment-audit")
    has_pit = any(config.get(key) for key in (
        "financial_manifest", "shareholder_activity_manifest", "pledge_manifest"
    ))
    if has_pit:
        required.append("pit-audit")
    required += ["export", "convert", "readback"]
    artifacts = _verify_phase_outputs(state, required, run_dir)

    coverage_path = Path(config["coverage_audit_json"])
    coverage_snapshot, coverage_artifact = _package_coverage_audit(
        run_dir, coverage_path, config.get("coverage_audit_sha256")
    )
    coverage = _read_json(coverage_snapshot)
    if "coverage_audit" in coverage:
        coverage = coverage["coverage_audit"]
    if coverage.get("status") != "complete":
        raise ValueError("market coverage audit is not complete")

    audits_dir = run_dir / "audits"
    lifecycle = _read_json(audits_dir / "lifecycle-coverage.json")
    if lifecycle.get("status") != "complete":
        raise ValueError("lifecycle coverage audit is not complete")
    _validate_audit_manifest_lineage(lifecycle, "security lifecycle")
    adjustment = None
    adjustment_sha256 = None
    if config.get("price_mode") == "qfq":
        adjustment_path = audits_dir / "adjustment-coverage.json"
        adjustment = _read_json(adjustment_path)
        adjustment_sha256 = _sha256(adjustment_path)
        if adjustment.get("status") != "complete":
            raise ValueError("adjustment coverage audit is not complete")
        _validate_audit_manifest_lineage(adjustment, "adjustment")
    pit = None
    if has_pit:
        pit = _read_json(audits_dir / "pit-inputs.json")
        if pit.get("status") != "complete" or pit.get("coverage_claim") is not False:
            raise ValueError("PIT audit is incomplete or has an invalid coverage claim")
        expected_pit = {
            "financial_facts": config.get("financial_manifest"),
            "shareholder_market_activity": config.get("shareholder_activity_manifest"),
            "shareholder_pledge": config.get("pledge_manifest"),
        }
        expected_pit = {dataset: manifest_id for dataset, manifest_id in expected_pit.items() if manifest_id}
        pit_datasets = pit.get("datasets", [])
        actual_pit = {
            item.get("dataset"): item.get("manifest_id")
            for item in pit_datasets if isinstance(item, dict)
        } if isinstance(pit_datasets, list) else {}
        if (not isinstance(pit_datasets, list) or len(actual_pit) != len(pit_datasets)
                or actual_pit != expected_pit):
            raise ValueError("PIT audit Manifest lineage differs from pipeline inputs")

    export = _read_json(run_dir / "csv" / "qlib_export_manifest.json")
    conversion = _read_json(run_dir / "bin" / "asharedata_conversion_manifest.json")
    readback = _read_json(run_dir / "bin" / "qlib_provider_readback.json")
    if export.get("format") != "qlib_csv":
        raise ValueError("Qlib CSV export manifest format is invalid")
    if export.get("price_mode") != config.get("price_mode"):
        raise ValueError("Qlib export price mode differs from pipeline configuration")
    if export.get("stock_daily_manifest_id") != config.get("stock_daily_manifest"):
        raise ValueError("Qlib export stock-daily source manifest differs from pipeline configuration")
    if export.get("coverage_audit_sha256") != config.get("coverage_audit_sha256"):
        raise ValueError("Qlib export market coverage audit hash differs from pipeline input evidence")
    lifecycle_sha256 = _sha256(audits_dir / "lifecycle-coverage.json")
    if export.get("lifecycle_audit_sha256") != lifecycle_sha256:
        raise ValueError("Qlib export lifecycle audit hash differs from packaged lifecycle evidence")
    if config.get("price_mode") == "qfq" and export.get("adjustment_manifest_id") != config.get("adjustment_manifest"):
        raise ValueError("Qlib export adjustment source manifest differs from pipeline configuration")
    if config.get("price_mode") == "qfq" and export.get("adjustment_audit_sha256") != adjustment_sha256:
        raise ValueError("Qlib export adjustment audit hash differs from packaged adjustment evidence")
    if conversion.get("status") != "completed":
        raise ValueError("Qlib BIN conversion is not completed")
    if readback.get("status") != "passed":
        raise ValueError("Qlib DataProvider readback did not pass")

    expected_fields = ["open", "high", "low", "close", "volume", "money", "factor"]
    export_symbols = export.get("symbols")
    export_rows = export.get("rows")
    output_audit = conversion.get("output_audit")
    input_audit = conversion.get("input_audit")
    if not isinstance(export_symbols, int) or export_symbols <= 0:
        raise ValueError("Qlib export manifest has an invalid instrument count")
    if not isinstance(export_rows, int) or export_rows <= 0:
        raise ValueError("Qlib export manifest has an invalid row count")
    if not isinstance(input_audit, dict) or not isinstance(output_audit, dict):
        raise ValueError("Qlib conversion manifest is missing input/output audits")
    if (input_audit.get("instrument_count") != export_symbols
            or input_audit.get("row_count") != export_rows):
        raise ValueError("Qlib conversion input counts differ from CSV export manifest")
    if (readback.get("instrument_count") != export_symbols
            or readback.get("row_count") != export_rows):
        raise ValueError("Qlib DataProvider readback counts differ from CSV export manifest")
    if readback.get("fields") != expected_fields:
        raise ValueError("Qlib DataProvider readback field inventory is incomplete or reordered")
    expected_bins = export_symbols * len(expected_fields)
    if (output_audit.get("feature_bin_count") != expected_bins
            or len(output_audit.get("feature_files", [])) != expected_bins):
        raise ValueError("Qlib BIN feature inventory does not match instrument/field counts")
    if (output_audit.get("instrument_rows") != export_symbols
            or output_audit.get("calendar_rows") != input_audit.get("calendar_date_count")):
        raise ValueError("Qlib BIN dimensions differ from conversion input audit")

    artifacts.append({
        "phase": "audit-snapshot",
        "label": "market-daily-coverage",
        **coverage_artifact,
    })

    pit_lineage = ([
        {
            "dataset": item.get("dataset"),
            "manifest_id": item.get("manifest_id"),
        }
        for item in (pit.get("datasets", []) if pit else [])
    ])
    report = {
        "manifest_version": "1.2.0",
        "artifact_path_format": "run_dir_relative_posix",
        "status": "completed",
        "dataset_type": "qlib_daily_price_provider",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_dir": str(run_dir),
        "config_fingerprint": state.get("config_fingerprint"),
        "input_config": config,
        "phase_order": required,
        "source_lineage": {
            "stock_daily_preferred": {
                "manifest_id": export.get("stock_daily_manifest_id"),
            },
            "security_lifecycle": {
                "source_manifest_ids": lifecycle.get("source_manifest_ids", []),
                "catalog_verified_source_manifests": lifecycle.get("catalog_verified_source_manifests", []),
            },
            "adjustment_factors": ({
                "manifest_id": export.get("adjustment_manifest_id"),
                "source_manifest_ids": adjustment.get("source_manifest_ids", []),
                "catalog_verified_source_manifests": adjustment.get("catalog_verified_source_manifests", []),
            } if adjustment else None),
            "point_in_time_inputs": pit_lineage,
        },
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
        "audit_summary": {
            "market_daily_coverage": {
                "status": coverage.get("status"),
                "path": coverage_artifact["path"],
                "sha256": coverage_artifact["sha256"],
                "source_sha256": coverage_artifact["source_sha256"],
            },
            "security_lifecycle": {
                "status": lifecycle.get("status"),
                "sha256": _sha256(audits_dir / "lifecycle-coverage.json"),
            },
            "adjustment": ({
                "status": adjustment.get("status"),
                "sha256": _sha256(audits_dir / "adjustment-coverage.json"),
                "coverage_as_of_date": adjustment.get("coverage_as_of_date"),
            } if adjustment else None),
            "point_in_time_inputs": ({
                "status": pit.get("status"),
                "coverage_claim": pit.get("coverage_claim"),
                "datasets": pit.get("datasets", []),
                "sha256": _sha256(audits_dir / "pit-inputs.json"),
            } if pit else None),
            "qlib_provider_readback": {
                "status": readback.get("status"),
                "instrument_count": readback.get("instrument_count"),
                "row_count": readback.get("row_count"),
                "fields": readback.get("fields"),
            },
        },
        "dataset_summary": {
            "price_mode": export.get("price_mode"),
            "start_date": export.get("start_date"),
            "end_date": export.get("end_date"),
            "instrument_count": export.get("symbols"),
            "row_count": export.get("rows"),
            "feature_bin_count": conversion.get("output_audit", {}).get("feature_bin_count"),
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    state_path = args.state or args.run_dir / "pipeline-state.json"
    output_path = args.output or args.run_dir / "research_dataset_manifest.json"
    print(json.dumps(build_release_manifest(args.run_dir, state_path, output_path),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
