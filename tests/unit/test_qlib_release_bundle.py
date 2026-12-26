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
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = unsafe
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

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
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = "escape.bin"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="escapes bundle directory"):
        verify_release_bundle(tmp_path)



@pytest.mark.parametrize("unsafe", ["C:/outside.bin", "C:\\\\outside.bin", "csv/./sample.csv"])
def test_release_bundle_rejects_windows_and_noncanonical_paths(tmp_path, unsafe):
    _write_bundle(tmp_path)
    manifest_path = tmp_path / "research_dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = unsafe
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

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
