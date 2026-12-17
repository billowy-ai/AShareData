from pathlib import Path

import pytest

from ashare_data.storage.layout import (
    DEFAULT_DIRECTORIES,
    initialize_layout,
    validate_layout,
)


def test_initialize_layout_creates_all_required_directories(tmp_path: Path) -> None:
    report = initialize_layout(tmp_path)

    assert report.passed
    assert len(report.required) == len(DEFAULT_DIRECTORIES)
    assert all((tmp_path / relative).is_dir() for relative in DEFAULT_DIRECTORIES)


def test_validate_layout_reports_missing_directories(tmp_path: Path) -> None:
    (tmp_path / "configs" / "schemas").mkdir(parents=True)

    report = validate_layout(tmp_path, ["configs/schemas", "data/raw/tqcenter"])

    assert report.passed is False
    assert report.missing == ("data/raw/tqcenter",)


def test_initialize_layout_is_idempotent_and_preserves_legacy_st_data(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "data" / "st" / "legacy.csv"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("date,is_st\n2020-01-02,true\n", encoding="utf-8")

    first = initialize_layout(tmp_path)
    second = initialize_layout(tmp_path)

    assert first.passed and second.passed
    assert legacy.read_text(encoding="utf-8").startswith("date,is_st")


@pytest.mark.parametrize("unsafe", ["../outside", "/absolute/path", "data\\raw"])
def test_layout_rejects_unsafe_paths(unsafe: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        initialize_layout(tmp_path, [unsafe])


def test_layout_rejects_duplicate_paths(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="duplicates"):
        initialize_layout(tmp_path, ["data/raw", "data/raw"])
