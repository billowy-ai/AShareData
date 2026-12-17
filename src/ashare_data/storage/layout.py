"""Initialize and validate the repository's standard data directory layout."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable


DEFAULT_DIRECTORIES: tuple[str, ...] = (
    "configs/sources",
    "configs/schemas",
    "configs/collection",
    "data/raw/tqcenter",
    "data/raw/akshare",
    "data/raw/cninfo",
    "data/raw/exchange",
    "data/normalized/reference/security",
    "data/normalized/reference/calendar",
    "data/normalized/market/stock_daily",
    "data/normalized/market/index_daily",
    "data/normalized/market/sector_daily",
    "data/normalized/corporate_actions",
    "data/normalized/events/security_events",
    "data/normalized/events/trading_status",
    "data/normalized/financial",
    "data/normalized/shareholders",
    "data/normalized/industry",
    "data/derived/adjusted/forward",
    "data/derived/adjusted/backward",
    "data/derived/adjusted/dynamic",
    "data/derived/factors/alpha158",
    "data/derived/factors/alpha191",
    "data/derived/factors/financial",
    "data/derived/factors/shareholder",
    "data/derived/factors/industry",
    "data/derived/qlib/csv",
    "data/derived/qlib/bin",
    "data/derived/research",
    "metadata/manifests",
    "metadata/quality_reports",
    "scripts/collectors",
    "scripts/normalizers",
    "scripts/validators",
    "scripts/exporters",
    "tests/unit",
    "tests/integration",
    "tests/data_quality",
)


@dataclass(frozen=True)
class LayoutReport:
    root: Path
    required: tuple[str, ...]
    missing: tuple[str, ...]
    unexpected: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.missing and not self.unexpected


def _validate_relative_paths(paths: Iterable[str]) -> tuple[str, ...]:
    normalized = []
    for value in paths:
        if not isinstance(value, str) or not value:
            raise ValueError("directory paths must be non-empty strings")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "." in path.parts:
            raise ValueError(f"directory path must be a safe relative path: {value!r}")
        if "\\" in value:
            raise ValueError(f"directory path must use POSIX separators: {value!r}")
        normalized.append(path.as_posix())
    if len(set(normalized)) != len(normalized):
        raise ValueError("directory paths must not contain duplicates")
    return tuple(normalized)


def initialize_layout(
    root: str | Path,
    directories: Iterable[str] = DEFAULT_DIRECTORIES,
) -> LayoutReport:
    """Create required directories without deleting or moving existing data."""
    base = Path(root).expanduser().resolve()
    required = _validate_relative_paths(directories)
    for relative in required:
        (base / relative).mkdir(parents=True, exist_ok=True)
    return validate_layout(base, required)


def validate_layout(
    root: str | Path,
    directories: Iterable[str] = DEFAULT_DIRECTORIES,
) -> LayoutReport:
    """Report missing required directories; unrelated legacy paths are ignored."""
    base = Path(root).expanduser().resolve()
    required = _validate_relative_paths(directories)
    missing = tuple(path for path in required if not (base / path).is_dir())
    # Legacy assets such as data/st are intentionally not classified as errors.
    return LayoutReport(root=base, required=required, missing=missing, unexpected=())


def default_layout_paths() -> tuple[str, ...]:
    """Return the immutable default directory contract."""
    return DEFAULT_DIRECTORIES
