from pathlib import Path

import pytest
import yaml

from ashare_data.storage.layout import DEFAULT_DIRECTORIES, initialize_layout, load_layout_config, validate_layout


def test_machine_readable_layout_config_matches_default_contract():
    assert load_layout_config() == DEFAULT_DIRECTORIES
    assert "data/normalized/market/stock_daily" in DEFAULT_DIRECTORIES


def test_initialize_layout_dry_run_reports_without_creating(tmp_path: Path):
    report = initialize_layout(tmp_path, ["configs/schemas", "data/raw/tqcenter"], dry_run=True)
    assert report.missing == ("configs/schemas", "data/raw/tqcenter")
    assert not (tmp_path / "configs").exists()


def test_initialize_layout_creates_required_directories(tmp_path: Path):
    report = initialize_layout(tmp_path, ["configs/schemas", "data/raw/tqcenter"])
    assert report.passed
    assert all((tmp_path / item).is_dir() for item in report.required)


def test_validate_layout_reports_missing_directories(tmp_path: Path):
    (tmp_path / "configs" / "schemas").mkdir(parents=True)
    report = validate_layout(tmp_path, ["configs/schemas", "data/raw/tqcenter"])
    assert not report.passed
    assert report.missing == ("data/raw/tqcenter",)


def test_initialize_is_idempotent_and_preserves_legacy_st_data(tmp_path: Path):
    legacy = tmp_path / "data" / "st" / "legacy.csv"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("date,is_st\n2020-01-02,true\n", encoding="utf-8")
    first, second = initialize_layout(tmp_path), initialize_layout(tmp_path)
    assert first.passed and second.passed
    assert legacy.read_text(encoding="utf-8").startswith("date,is_st")


@pytest.mark.parametrize("unsafe", ["../outside", "/absolute/path", "data\\raw", "./data"])
def test_layout_rejects_unsafe_paths(unsafe: str, tmp_path: Path):
    with pytest.raises(ValueError):
        initialize_layout(tmp_path, [unsafe])


def test_layout_rejects_duplicate_paths(tmp_path: Path):
    with pytest.raises(ValueError, match="duplicates"):
        initialize_layout(tmp_path, ["data/raw", "data/raw"])


def test_layout_rejects_file_directory_collision(tmp_path: Path):
    (tmp_path / "data").write_text("not a directory", encoding="utf-8")
    report = validate_layout(tmp_path, ["data/raw"])
    assert not report.passed
    assert report.invalid and "not a directory" in report.invalid[0]
    with pytest.raises(ValueError, match="Invalid storage layout"):
        initialize_layout(tmp_path, ["data/raw"])


def test_layout_rejects_symlink_escape(tmp_path: Path):
    outside = tmp_path.parent / (tmp_path.name + "_outside")
    outside.mkdir()
    try:
        try:
            (tmp_path / "data").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("Windows account lacks symbolic-link privilege")
            raise
        report = validate_layout(tmp_path, ["data/raw"])
        assert not report.passed
        assert report.invalid and "symlink" in report.invalid[0]
    finally:
        if (tmp_path / "data").is_symlink():
            (tmp_path / "data").unlink()
        outside.rmdir()


def test_unrelated_legacy_paths_are_not_reported_as_errors(tmp_path: Path):
    (tmp_path / "data" / "st").mkdir(parents=True)
    report = validate_layout(tmp_path, ["configs/schemas"])
    assert report.missing == ("configs/schemas",)
    assert report.unexpected == ()
