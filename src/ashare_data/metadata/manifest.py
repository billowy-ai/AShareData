"""Immutable, content-addressed manifests for dataset files and lineage."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable
from uuid import uuid4

_HEX_64 = set("0123456789abcdef")
_DATASET_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_SOURCE_ID = re.compile(r"^[a-z][a-z0-9_]*$")


def _utc(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ManifestFile:
    path: str
    sha256: str
    size_bytes: int
    row_count: int | None = None
    schema_fingerprint: str | None = None

    def __post_init__(self) -> None:
        normalized = self.path.replace("\\", "/")
        candidate = PurePosixPath(normalized)
        windows = PureWindowsPath(self.path)
        if (not self.path or candidate.is_absolute() or windows.drive or windows.root
                or ".." in candidate.parts or candidate == PurePosixPath(".")):
            raise ValueError("manifest file path must be a safe relative path")
        if candidate.as_posix() != normalized:
            raise ValueError("manifest file path must use normalized relative separators")
        if len(self.sha256) != 64 or any(ch not in _HEX_64 for ch in self.sha256):
            raise ValueError("sha256 must be a 64-character lowercase hexadecimal digest")
        if self.size_bytes < 0 or (self.row_count is not None and self.row_count < 0):
            raise ValueError("file size and row_count cannot be negative")
        if self.schema_fingerprint is not None and (
            len(self.schema_fingerprint) != 64 or any(ch not in _HEX_64 for ch in self.schema_fingerprint)
        ):
            raise ValueError("schema_fingerprint must be a SHA-256 digest")


@dataclass(frozen=True)
class DatasetManifest:
    manifest_id: str
    dataset_name: str
    dataset_version: str
    layer: str
    source_id: str | None
    collected_at: datetime
    run_id: str
    schema_registry_version: str
    code_version: str
    files: tuple[ManifestFile, ...]
    row_count: int
    min_date: date | None = None
    max_date: date | None = None
    parent_manifest_ids: tuple[str, ...] = ()
    parameters: dict[str, Any] | None = None
    quality_status: str = "not_checked"

    def __post_init__(self) -> None:
        if not isinstance(self.dataset_name, str) or not _DATASET_NAME.fullmatch(self.dataset_name):
            raise ValueError("dataset_name must be a safe snake_case identifier")
        if not isinstance(self.dataset_version, str) or not self.dataset_version.strip():
            raise ValueError("dataset_version must be a non-empty string")
        if self.source_id is not None and (
            not isinstance(self.source_id, str) or not _SOURCE_ID.fullmatch(self.source_id)
        ):
            raise ValueError("source_id must be a safe identifier")
        if self.layer not in {"RAW", "NORMALIZED", "DERIVED"}:
            raise ValueError("layer must be RAW, NORMALIZED or DERIVED")
        if not self.run_id or not self.schema_registry_version or not self.code_version:
            raise ValueError("run_id, schema_registry_version and code_version are required")
        if not self.files:
            raise ValueError("manifest must contain at least one file")
        if not isinstance(self.row_count, int) or isinstance(self.row_count, bool) or self.row_count < 0:
            raise ValueError("row_count must be a non-negative integer")
        if self.parameters is not None and not isinstance(self.parameters, dict):
            raise ValueError("parameters must be a mapping")
        if len({item.path for item in self.files}) != len(self.files):
            raise ValueError("manifest contains duplicate file paths")
        if self.quality_status not in {"not_checked", "passed", "failed"}:
            raise ValueError("quality_status must be not_checked, passed or failed")
        object.__setattr__(self, "collected_at", _utc(self.collected_at, "collected_at"))
        for name in ("min_date", "max_date"):
            value = getattr(self, name)
            if isinstance(value, datetime):
                raise TypeError(f"{name} must be a date, not datetime")
            if isinstance(value, str):
                value = date.fromisoformat(value)
                object.__setattr__(self, name, value)
        if self.min_date and self.max_date and self.min_date > self.max_date:
            raise ValueError("min_date cannot be later than max_date")
        if len(set(self.parent_manifest_ids)) != len(self.parent_manifest_ids):
            raise ValueError("parent_manifest_ids contains duplicates")
        if len(self.manifest_id) != 64 or any(ch not in _HEX_64 for ch in self.manifest_id):
            raise ValueError("manifest_id must be a SHA-256 digest")

    def payload(self) -> dict[str, Any]:
        return {
            "dataset_name": self.dataset_name, "dataset_version": self.dataset_version,
            "layer": self.layer, "source_id": self.source_id,
            "collected_at": self.collected_at.isoformat(), "run_id": self.run_id,
            "schema_registry_version": self.schema_registry_version, "code_version": self.code_version,
            "files": [asdict(item) for item in self.files], "row_count": self.row_count,
            "min_date": self.min_date.isoformat() if self.min_date else None,
            "max_date": self.max_date.isoformat() if self.max_date else None,
            "parent_manifest_ids": list(self.parent_manifest_ids),
            "parameters": self.parameters or {}, "quality_status": self.quality_status,
        }

    def to_dict(self) -> dict[str, Any]:
        return {"manifest_id": self.manifest_id, **self.payload()}


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def build_manifest(
    *, dataset_name: str, dataset_version: str, layer: str, source_id: str | None,
    collected_at: datetime, run_id: str | None, schema_registry_version: str,
    code_version: str, files: Iterable[ManifestFile], row_count: int,
    min_date: date | str | None = None, max_date: date | str | None = None,
    parent_manifest_ids: Iterable[str] = (), parameters: dict[str, Any] | None = None,
    quality_status: str = "not_checked",
) -> DatasetManifest:
    items = tuple(sorted(files, key=lambda item: item.path))
    temporary = DatasetManifest(
        manifest_id="0" * 64, dataset_name=dataset_name, dataset_version=dataset_version,
        layer=layer, source_id=source_id, collected_at=collected_at, run_id=run_id or str(uuid4()),
        schema_registry_version=schema_registry_version, code_version=code_version,
        files=items, row_count=row_count, min_date=min_date, max_date=max_date,
        parent_manifest_ids=tuple(parent_manifest_ids), parameters=parameters or {},
        quality_status=quality_status,
    )
    digest = hashlib.sha256(_canonical_json(temporary.payload()).encode("utf-8")).hexdigest()
    return DatasetManifest(manifest_id=digest, **{
        key: value for key, value in temporary.__dict__.items() if key != "manifest_id"
    })


def file_record(
    path: str | Path, *, root: str | Path, row_count: int | None = None,
    schema_fingerprint: str | None = None,
) -> ManifestFile:
    source = Path(path).resolve(strict=True)
    base = Path(root).resolve(strict=True)
    try:
        relative = source.relative_to(base)
    except ValueError as exc:
        raise ValueError("file must be located inside the manifest root") from exc
    if not source.is_file():
        raise ValueError("manifest file must be a regular file")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return ManifestFile(relative.as_posix(), digest.hexdigest(), source.stat().st_size, row_count, schema_fingerprint)


def write_manifest(manifest: DatasetManifest, root: str | Path) -> Path:
    target = Path(root) / manifest.dataset_name / f"{manifest.manifest_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{manifest.manifest_id}.", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(manifest.to_dict(), stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if read_manifest(target) != manifest:
                raise ValueError("existing manifest content conflicts with requested manifest")
        temporary.unlink()
    finally:
        if temporary.exists():
            temporary.unlink()
    return target


def read_manifest(path: str | Path) -> DatasetManifest:
    with Path(path).open("r", encoding="utf-8") as stream:
        data = json.load(stream)
    files = tuple(ManifestFile(**item) for item in data.pop("files"))
    manifest = DatasetManifest(
        manifest_id=data.pop("manifest_id"), files=files,
        collected_at=datetime.fromisoformat(data.pop("collected_at")),
        min_date=data.pop("min_date"), max_date=data.pop("max_date"),
        parent_manifest_ids=tuple(data.pop("parent_manifest_ids", [])),
        parameters=data.pop("parameters", {}), **data,
    )
    expected = hashlib.sha256(_canonical_json(manifest.payload()).encode("utf-8")).hexdigest()
    if expected != manifest.manifest_id:
        raise ValueError("manifest content hash does not match manifest_id")
    return manifest
