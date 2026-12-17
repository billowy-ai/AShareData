"""Initialize and validate the standard data directory layout."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable

import yaml

_CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "storage-layout.yaml"


@dataclass(frozen=True)
class LayoutReport:
    root: Path
    required: tuple[str, ...]
    missing: tuple[str, ...]
    unexpected: tuple[str, ...] = ()
    invalid: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.missing and not self.invalid


def _validate_relative_paths(paths: Iterable[str]) -> tuple[str, ...]:
    normalized = []
    for value in paths:
        if not isinstance(value, str) or not value:
            raise ValueError("directory paths must be non-empty strings")
        raw_parts = value.split("/")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in raw_parts) or "\\" in value:
            raise ValueError(f"directory path must be a safe POSIX relative path: {value!r}")
        normalized.append(path.as_posix())
    if len(set(normalized)) != len(normalized):
        raise ValueError("directory paths must not contain duplicates")
    return tuple(normalized)

def load_layout_config(path: str | Path = _CONFIG_PATH) -> tuple[str, ...]:
    """Load the machine-readable directory contract."""
    try:
        with Path(path).open("r", encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Cannot load storage layout config: {exc}") from exc
    if not isinstance(config, dict) or not isinstance(config.get("version"), str):
        raise ValueError("Storage layout config must declare a version")
    directories = config.get("directories")
    if not isinstance(directories, list) or not directories:
        raise ValueError("Storage layout config must declare non-empty directories")
    return _validate_relative_paths(directories)


DEFAULT_DIRECTORIES = load_layout_config()


def _inspect_path(base: Path, relative: str) -> str | None:
    current = base
    for part in PurePosixPath(relative).parts:
        current = current / part
        if current.is_symlink():
            return f"{relative}: symlink component is not allowed ({current})"
        if current.exists() and not current.is_dir():
            return f"{relative}: path component is not a directory ({current})"
    return None


def validate_layout(root: str | Path, directories: Iterable[str] = DEFAULT_DIRECTORIES) -> LayoutReport:
    """Report missing or invalid required paths; unrelated legacy paths are ignored."""
    base = Path(root).expanduser().resolve()
    required = _validate_relative_paths(directories)
    missing, invalid = [], []
    for relative in required:
        issue = _inspect_path(base, relative)
        if issue:
            invalid.append(issue)
        elif not (base / relative).is_dir():
            missing.append(relative)
    return LayoutReport(base, required, tuple(missing), (), tuple(invalid))


def initialize_layout(
    root: str | Path,
    directories: Iterable[str] = DEFAULT_DIRECTORIES,
    *,
    dry_run: bool = False,
) -> LayoutReport:
    """Create required directories idempotently; dry_run reports without writing.

    Existing unrelated directories/files (including legacy data/st) are preserved.
    Symlink components and file-vs-directory collisions are rejected.
    """
    base = Path(root).expanduser().resolve()
    required = _validate_relative_paths(directories)
    before = validate_layout(base, required)
    if before.invalid:
        raise ValueError("Invalid storage layout: " + "; ".join(before.invalid))
    if not dry_run:
        for relative in before.missing:
            (base / relative).mkdir(parents=True, exist_ok=True)
    return validate_layout(base, required)


def default_layout_paths() -> tuple[str, ...]:
    """Return the immutable directory contract loaded from configs/storage-layout.yaml."""
    return DEFAULT_DIRECTORIES
