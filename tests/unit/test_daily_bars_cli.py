from pathlib import Path

import pytest

from scripts.collect_daily_bars import _parse_security_codes


def test_security_codes_file_supports_lines_commas_bom_and_comments(tmp_path: Path):
    path = tmp_path / "universe.txt"
    path.write_text("\ufeff600000.SH, 000001.SZ\n\n# comment\n300750.SZ # inline note\n", encoding="utf-8")
    assert _parse_security_codes(None, str(path)) == (
        "600000.SH", "000001.SZ", "300750.SZ",
    )


def test_security_codes_inline_input_is_normalized():
    assert _parse_security_codes("600000.sh, 000001.sz", None) == (
        "600000.SH", "000001.SZ",
    )


@pytest.mark.parametrize(
    ("inline", "file_path", "message"),
    [
        (None, None, "exactly one"),
        ("600000.SH", "universe.txt", "exactly one"),
        (" , ", None, "no securities"),
        ("600000.SH,600000.sh", None, "duplicate"),
    ],
)
def test_security_codes_input_rejects_ambiguous_or_duplicate_values(inline, file_path, message):
    with pytest.raises(ValueError, match=message):
        _parse_security_codes(inline, file_path)


def test_security_codes_file_missing_path_is_reported():
    with pytest.raises(OSError):
        _parse_security_codes(None, "missing-security-universe.txt")
