import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "collect_st_data.py"
SPEC = importlib.util.spec_from_file_location("collect_st_data", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_normalize_is_st_preserves_unknown():
    assert MODULE.normalize_is_st("1") == "1"
    assert MODULE.normalize_is_st("0") == "0"
    assert MODULE.normalize_is_st("") == ""
    assert MODULE.normalize_is_st(None) == ""


def test_code_to_filename():
    assert MODULE.code_to_filename("sh.600000") == "sh_600000.csv.gz"
    assert MODULE.code_to_filename("sz.000001") == "sz_000001.csv.gz"
