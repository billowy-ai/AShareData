#!/usr/bin/env python3
"""Verify a relocated D09 Qlib release bundle using run-directory-relative paths."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reject_symlink_components(root: Path, parts: tuple[str, ...], relative: str) -> None:
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"release artifact path traverses a symlink: {relative}")


def verify_release_bundle(run_dir: Path, manifest_path: Path | None = None) -> dict:
    root = run_dir.resolve()
    manifest_candidate = manifest_path or root / "research_dataset_manifest.json"
    if manifest_candidate.is_symlink():
        raise ValueError("release manifest must not be a symlink")
    manifest_file = manifest_candidate.resolve()
    try:
        manifest_file.relative_to(root)
    except ValueError as exc:
        raise ValueError("release manifest must be inside the bundle directory") from exc
    if not manifest_file.is_file():
        raise ValueError(f"release manifest is missing: {manifest_file}")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("release manifest is not valid JSON") from exc
    if not isinstance(manifest, dict):
        raise ValueError("release manifest must be a JSON object")
    version = manifest.get("manifest_version")
    if version not in {"1.1.0", "1.2.0"} or manifest.get("status") != "completed":
        raise ValueError("release manifest version/status is not verifiable")
    if manifest.get("artifact_path_format") != "run_dir_relative_posix":
        raise ValueError("release artifact path format is not portable")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("release manifest has no artifact inventory")

    verified, seen = [], set()
    for item in artifacts:
        if not isinstance(item, dict):
            raise ValueError("release artifact entry must be an object")
        relative = item.get("path")
        if not isinstance(relative, str) or not relative:
            raise ValueError("release artifact path must be a non-empty relative path")
        posix = PurePosixPath(relative)
        if (posix.is_absolute() or PureWindowsPath(relative).is_absolute()
                or bool(PureWindowsPath(relative).drive) or ".." in posix.parts
                or "." in relative.split("/") or posix.as_posix() != relative
                or "\\" in relative):
            raise ValueError(f"release artifact path is not a safe relative path: {relative}")
        if relative in seen:
            raise ValueError(f"duplicate release artifact path: {relative}")
        seen.add(relative)
        _reject_symlink_components(root, posix.parts, relative)
        target = root.joinpath(*posix.parts)
        try:
            target.resolve().relative_to(root)
        except ValueError as exc:
            raise ValueError(f"release artifact escapes bundle directory: {relative}") from exc
        expected_hash = item.get("sha256")
        expected_size = item.get("size_bytes")
        if not target.is_file():
            raise ValueError(f"release artifact is missing: {relative}")
        if not isinstance(expected_hash, str) or _sha256(target) != expected_hash:
            raise ValueError(f"release artifact SHA-256 mismatch: {relative}")
        if (not isinstance(expected_size, int) or isinstance(expected_size, bool)
                or expected_size < 0 or target.stat().st_size != expected_size):
            raise ValueError(f"release artifact size mismatch: {relative}")
        verified.append(relative)

    if manifest.get("artifact_count") != len(artifacts):
        raise ValueError("release artifact_count does not match artifact inventory")
    if version == "1.2.0":
        audit_summary = manifest.get("audit_summary")
        coverage = (audit_summary.get("market_daily_coverage")
                    if isinstance(audit_summary, dict) else None)
        coverage_path = coverage.get("path") if isinstance(coverage, dict) else None
        inventory_item = next((item for item in artifacts
                               if isinstance(item, dict) and item.get("path") == coverage_path), None)
        if not isinstance(coverage_path, str) or inventory_item is None:
            raise ValueError("release bundle is missing its packaged market coverage audit")
        if (coverage.get("sha256") != inventory_item.get("sha256")
                or coverage.get("source_sha256") != inventory_item.get("sha256")):
            raise ValueError("market coverage audit summary hash does not match its packaged artifact")

        lineage = manifest.get("source_lineage")
        input_config = manifest.get("input_config")
        stock_lineage = (lineage.get("stock_daily_preferred")
                         if isinstance(lineage, dict) else None)
        if (not isinstance(input_config, dict) or not isinstance(stock_lineage, dict)
                or stock_lineage.get("manifest_id") != input_config.get("stock_daily_manifest")):
            raise ValueError("release source lineage does not match its pipeline input configuration")
    return {
        "status": "verified",
        "manifest": str(manifest_file),
        "artifact_count": len(verified),
        "verified_artifacts": verified,
        "source_coverage_rechecked": False,
        "note": "Artifact integrity only; source coverage and real-data correctness require their original audits and evidence.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_release_bundle(args.run_dir, args.manifest),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
