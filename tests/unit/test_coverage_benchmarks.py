import json

import pytest

from ashare_data.coverage import (build_coverage_scope_key, load_coverage_benchmarks,
                                  register_coverage_evidence)
from ashare_data.metadata import MetadataCatalog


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



def test_register_coverage_requires_provenance_and_persists_it(tmp_path):
    from pathlib import Path

    definitions = load_coverage_benchmarks(
        Path(__file__).parents[2] / "configs" / "health" / "coverage-benchmarks.json"
    )
    payload = {
        "targets": [{
            "dataset_name": "trade_calendar",
            "scope": {"market": "CN", "calendar_year": 2026},
            "expected_count": 240,
            "denominator_evidence": {
                "reference": "official-calendar-sample",
                "method": "count official sessions",
                "measured_at": "2026-12-19T00:00:00+08:00",
            },
        }],
        "observations": [{
            "dataset_name": "trade_calendar",
            "scope": {"market": "CN", "calendar_year": 2026},
            "observed_count": 239,
            "measured_at": "2026-12-19T00:01:00+08:00",
            "evidence": {"reference": "normalized-calendar-manifest", "method": "count unique sessions"},
        }],
    }
    with MetadataCatalog(tmp_path / "coverage.duckdb") as catalog:
        result = register_coverage_evidence(catalog, payload, definitions)
        assert result == {"target_count": 1, "observation_count": 1}
        inventory = catalog.health_evidence_inventory()
    target = inventory["health_coverage_targets"][0]
    assert target["expected_count"] == 240
    assert "official-calendar-sample" in target["denominator_evidence_json"]


def test_register_coverage_rejects_missing_denominator_provenance(tmp_path):
    from pathlib import Path

    definitions = load_coverage_benchmarks(
        Path(__file__).parents[2] / "configs" / "health" / "coverage-benchmarks.json"
    )
    payload = {"targets": [{
        "dataset_name": "trade_calendar",
        "scope": {"market": "CN", "calendar_year": 2026},
        "expected_count": 240,
    }]}
    with MetadataCatalog(tmp_path / "coverage-invalid.duckdb") as catalog:
        with pytest.raises(ValueError, match="denominator reference"):
            register_coverage_evidence(catalog, payload, definitions)



def test_register_coverage_rejects_observation_above_expected_denominator(tmp_path):
    from pathlib import Path

    definitions = load_coverage_benchmarks(
        Path(__file__).parents[2] / "configs" / "health" / "coverage-benchmarks.json"
    )
    payload = {
        "targets": [{
            "dataset_name": "trade_calendar",
            "scope": {"market": "CN", "calendar_year": 2026},
            "expected_count": 240,
            "denominator_evidence": {
                "reference": "official-calendar", "method": "count official sessions",
                "measured_at": "2026-12-19T00:00:00+08:00",
            },
        }],
        "observations": [{
            "dataset_name": "trade_calendar",
            "scope": {"market": "CN", "calendar_year": 2026},
            "observed_count": 241,
            "measured_at": "2026-12-19T00:01:00+08:00",
            "evidence": {"reference": "normalized", "method": "count unique sessions"},
        }],
    }
    with MetadataCatalog(tmp_path / "coverage-overcount.duckdb") as catalog:
        with pytest.raises(ValueError, match="exceeds expected_count"):
            register_coverage_evidence(catalog, payload, definitions)
