import json

import pytest

from ashare_data.coverage import build_coverage_scope_key, load_coverage_benchmarks


def test_coverage_benchmarks_are_explicit_and_do_not_supply_denominator_counts():
    from pathlib import Path

    path = Path(__file__).parents[2] / "configs" / "health" / "coverage-benchmarks.json"
    payload = load_coverage_benchmarks(path)
    assert payload["policy"]["expected_count_is_never_inferred"] is True
    assert len(payload["benchmarks"]) >= 10
    assert all("expected_count" not in item for item in payload["benchmarks"])


def test_scope_key_uses_only_declared_dimensions():
    benchmark = {"scope_fields": ["market", "calendar_year"]}
    assert build_coverage_scope_key(benchmark, {"market": "CN", "calendar_year": 2026}) == "market=CN|calendar_year=2026"
    with pytest.raises(ValueError, match="missing"):
        build_coverage_scope_key(benchmark, {"market": "CN"})
    with pytest.raises(ValueError, match="extra"):
        build_coverage_scope_key(benchmark, {"market": "CN", "calendar_year": 2026, "venue": "SH"})
