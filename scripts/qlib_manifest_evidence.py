"""Validate audit evidence manifest IDs against the local MetadataCatalog."""
from __future__ import annotations

from typing import Iterable


def verify_source_manifests(catalog, manifest_ids: Iterable[str],
                            dataset_names: Iterable[str]) -> list[dict]:
    ids = list(manifest_ids)
    datasets = list(dataset_names)
    if not ids or any(not isinstance(value, str) or not value.strip() for value in ids):
        raise ValueError("source_manifest_ids must contain non-empty manifest IDs")
    if len(ids) != len(set(ids)):
        raise ValueError("source_manifest_ids must be unique")
    if not datasets or any(not isinstance(value, str) or not value.strip() for value in datasets):
        raise ValueError("at least one source manifest dataset must be specified")

    found = {}
    for dataset_name in sorted(set(datasets)):
        for manifest in catalog.list_manifests(dataset_name):
            manifest_id = manifest.get("manifest_id")
            if manifest_id in ids:
                if manifest.get("dataset_name") != dataset_name:
                    raise ValueError(f"catalog dataset mismatch for manifest {manifest_id}")
                found[manifest_id] = manifest

    missing = sorted(set(ids) - set(found))
    if missing:
        raise ValueError(f"source manifests are not registered in the allowed datasets: {missing}")
    failed = sorted(
        manifest_id for manifest_id, manifest in found.items()
        if manifest.get("quality_status") != "passed"
    )
    if failed:
        raise ValueError(f"source manifests have not passed quality checks: {failed}")
    return [
        {
            "manifest_id": manifest_id,
            "dataset_name": found[manifest_id]["dataset_name"],
            "quality_status": found[manifest_id]["quality_status"],
            "row_count": found[manifest_id].get("row_count"),
            "code_version": found[manifest_id].get("code_version"),
        }
        for manifest_id in ids
    ]
