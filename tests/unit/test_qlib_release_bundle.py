import hashlib
import json
from pathlib import Path

import pytest

from scripts.verify_qlib_release_bundle import verify_release_bundle


def _write_bundle(root: Path, relative: str = "csv/sample.csv"):
    artifact = root / relative
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(b"sample-data")
    manifest = {
        "manifest_version": "1.1.0",
        "artifact_path_format": "run_dir_relative_posix",
        "status": "completed",
        "artifact_count": 1,
        "artifacts": [{
            "phase": "export",
            "label": relative,
            "path": relative,
            "sha256": hashlib.sha256(b"sample-data").hexdigest(),
            "size_bytes": len(b"sample-data"),
        }],
    }
    (root / "research_dataset_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )


def _set_artifact_path(root: Path, relative: str) -> None:
    manifest_path = root / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = relative
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_release_bundle_verifies_after_relocation(tmp_path):
    original = tmp_path / "original"
    relocated = tmp_path / "relocated"
    _write_bundle(original)
    import shutil
    shutil.copytree(original, relocated)

    report = verify_release_bundle(relocated)
    assert report["status"] == "verified"
    assert report["artifact_count"] == 1
    assert report["source_coverage_rechecked"] is False


def test_release_bundle_rejects_tampered_artifact(tmp_path):
    _write_bundle(tmp_path)
    (tmp_path / "csv" / "sample.csv").write_bytes(b"tampered")

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_release_bundle(tmp_path)


@pytest.mark.parametrize("unsafe", ["../outside.bin", "/tmp/outside.bin", "a/../../b.bin"])
def test_release_bundle_rejects_path_traversal(tmp_path, unsafe):
    _write_bundle(tmp_path)
    _set_artifact_path(tmp_path, unsafe)

    with pytest.raises(ValueError, match="safe relative path"):
        verify_release_bundle(tmp_path)


def test_release_bundle_rejects_symlink_escape(tmp_path):
    _write_bundle(tmp_path)
    outside = tmp_path.parent / "outside.bin"
    outside.write_bytes(b"sample-data")
    link = tmp_path / "escape.bin"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    _set_artifact_path(tmp_path, "escape.bin")

    with pytest.raises(ValueError, match="symlink"):
        verify_release_bundle(tmp_path)


def test_release_bundle_rejects_internal_symlink_alias(tmp_path):
    _write_bundle(tmp_path)
    target = tmp_path / "csv" / "sample.csv"
    link = tmp_path / "csv" / "alias.csv"
    try:
        link.symlink_to(target.name)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    _set_artifact_path(tmp_path, "csv/alias.csv")

    with pytest.raises(ValueError, match="symlink"):
        verify_release_bundle(tmp_path)


@pytest.mark.parametrize("unsafe", ["C:/outside.bin", "C:\\\\outside.bin", "csv/./sample.csv"])
def test_release_bundle_rejects_windows_and_noncanonical_paths(tmp_path, unsafe):
    _write_bundle(tmp_path)
    _set_artifact_path(tmp_path, unsafe)

    with pytest.raises(ValueError, match="safe relative path"):
        verify_release_bundle(tmp_path)


def test_release_bundle_rejects_duplicate_artifact_paths(tmp_path):
    _write_bundle(tmp_path)
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"].append(dict(manifest["artifacts"][0]))
    manifest["artifact_count"] = 2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate release artifact path"):
        verify_release_bundle(tmp_path)


@pytest.mark.parametrize("size", [True, -1])
def test_release_bundle_rejects_invalid_size_metadata(tmp_path, size):
    _write_bundle(tmp_path)
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["size_bytes"] = size
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="size mismatch"):
        verify_release_bundle(tmp_path)


def test_release_bundle_rejects_symlink_manifest(tmp_path):
    _write_bundle(tmp_path)
    manifest = tmp_path / "research_dataset_manifest.json"
    real_manifest = tmp_path / "manifest-real.json"
    manifest.rename(real_manifest)
    try:
        manifest.symlink_to(real_manifest.name)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="manifest must not be a symlink"):
        verify_release_bundle(tmp_path)


def test_release_bundle_v12_requires_packaged_market_coverage_audit(tmp_path):
    _write_bundle(tmp_path)
    artifact = tmp_path / "audits" / "market-daily-coverage.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text('{"status":"complete"}', encoding="utf-8")
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["manifest_version"] = "1.2.0"
    manifest["audit_summary"] = {
        "market_daily_coverage": {
            "path": "audits/market-daily-coverage.json",
            "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            "source_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        }
    }
    manifest["input_config"] = {"stock_daily_manifest": "daily-1"}
    manifest["source_lineage"] = {"stock_daily_preferred": {"manifest_id": "daily-1"}}
    manifest["artifacts"].append({
        "phase": "audit-snapshot",
        "label": "market-daily-coverage",
        "path": "audits/market-daily-coverage.json",
        "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "size_bytes": artifact.stat().st_size,
    })
    manifest["artifact_count"] = 2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert verify_release_bundle(tmp_path)["artifact_count"] == 2

    manifest["artifacts"].pop()
    manifest["artifact_count"] = 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="missing its packaged market coverage audit"):
        verify_release_bundle(tmp_path)

    manifest["artifacts"].append({
        "phase": "audit-snapshot", "label": "market-daily-coverage",
        "path": "audits/market-daily-coverage.json",
        "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "size_bytes": artifact.stat().st_size,
    })
    manifest["artifact_count"] = 2
    manifest["audit_summary"]["market_daily_coverage"]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="summary hash does not match"):
        verify_release_bundle(tmp_path)
