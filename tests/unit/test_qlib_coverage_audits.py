from datetime import date

from scripts.audit_qlib_adjustment_coverage import build_adjustment_audit
from scripts.audit_qlib_lifecycle_coverage import build_lifecycle_audit


def _manifest():
    return {
        "format": "qlib_csv",
        "start_date": "2020-01-01",
        "end_date": "2026-12-31",
        "files": [{
            "symbol": "SH600000",
            "first_date": "2020-01-02",
            "last_date": "2026-12-30",
            "row_count": 100,
        }],
    }


def test_lifecycle_audit_requires_matching_verified_source_evidence():
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["lifecycle-manifest-1"],
        "catalog_verified_source_manifest_ids": ["lifecycle-manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    rows = [{
        "security_code": "600000.SH",
        "lifecycle_type": "listing",
        "valid_from": "1999-11-10",
        "valid_to": None,
        "source": "tqcenter",
        "source_record_id": "record-1",
    }]
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "complete"
    assert report["covered_symbols"] == ["SH600000"]
    assert report["missing_security_count"] == 0

    unverified = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence={**evidence, "source_coverage_verified": False},
        lifecycle_sha256="abc",
    )
    assert unverified["status"] == "coverage_gap"
    assert unverified["source_coverage_verified"] is False


def test_lifecycle_audit_rejects_delisting_before_last_exported_bar():
    rows = [
        {"security_code": "600000.SH", "lifecycle_type": "listing",
         "valid_from": "1999-11-10", "valid_to": None, "source": "tqcenter"},
        {"security_code": "600000.SH", "lifecycle_type": "delisting",
         "valid_from": "2025-01-01", "valid_to": None, "source": "exchange", "source_record_id": "delist-1"},
    ]
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["manifest-1"],
        "catalog_verified_source_manifest_ids": ["manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "coverage_gap"
    assert report["conflict_count"] == 1


def test_adjustment_audit_requires_exact_security_universe_and_horizon():
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["adjustment-manifest-1"],
        "catalog_verified_source_manifest_ids": ["adjustment-manifest-1"],
        "covered_symbols": ["SH600000"],
        "expected_start_date": "2020-01-01",
        "covered_through_date": "2027-01-01",
        "coverage_as_of_date": "2027-01-01",
        "conflict_count": 0,
        "unknown_terms_count": 0,
    }
    rows = [{
        "security_code": "600000.SH",
        "ex_date": "2024-06-01",
        "adjustment_factor": "1.25",
    }]
    report = build_adjustment_audit(
        csv_manifest=_manifest(), factor_rows=rows,
        evidence=evidence, factor_sha256="def",
    )
    assert report["status"] == "complete"
    assert report["covered_symbols"] == ["SH600000"]

    short = build_adjustment_audit(
        csv_manifest=_manifest(), factor_rows=rows,
        evidence={**evidence, "covered_through_date": "2026-12-30"},
        factor_sha256="def",
    )
    assert short["status"] == "coverage_gap"


def test_adjustment_audit_rejects_duplicate_and_non_positive_factors():
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["adjustment-manifest-1"],
        "covered_symbols": ["SH600000"],
        "expected_start_date": "2020-01-01",
        "covered_through_date": "2027-01-01",
        "conflict_count": 0,
        "unknown_terms_count": 0,
    }
    rows = [
        {"security_code": "600000.SH", "ex_date": "2024-06-01", "adjustment_factor": "0"},
        {"security_code": "600000.SH", "ex_date": "2024-06-01", "adjustment_factor": "1.2"},
    ]
    report = build_adjustment_audit(
        csv_manifest=_manifest(), factor_rows=rows,
        evidence=evidence, factor_sha256="def",
    )
    assert report["status"] == "coverage_gap"
    assert report["missing_factor_count"] == 2



def test_lifecycle_audit_respects_exclusive_valid_to_boundary():
    rows = [{
        "security_code": "600000.SH",
        "lifecycle_type": "listing",
        "valid_from": "1999-11-10",
        "valid_to": "2026-12-30",
        "source": "tqcenter",
        "source_record_id": "listing-1",
    }]
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "coverage_gap"
    assert report["conflict_count"] == 1


def test_lifecycle_audit_rejects_conflicting_listing_dates_across_sources():
    rows = [
        {
            "security_code": "600000.SH", "lifecycle_type": "listing",
            "valid_from": "1999-11-10", "valid_to": None,
            "source": "tqcenter", "source_record_id": "tq-1",
        },
        {
            "security_code": "600000.SH", "lifecycle_type": "listing",
            "valid_from": "1999-11-11", "valid_to": None,
            "source": "baostock", "source_record_id": "bs-1",
        },
    ]
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["manifest-1"],
        "catalog_verified_source_manifest_ids": ["manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "coverage_gap"
    assert report["conflict_count"] == 1


def test_lifecycle_audit_cannot_be_complete_without_catalog_verification():
    rows = [{
        "security_code": "600000.SH", "lifecycle_type": "listing",
        "valid_from": "1999-11-10", "valid_to": None,
        "source": "tqcenter", "source_record_id": "tq-1",
    }]
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "coverage_gap"
    assert report["source_coverage_verified"] is False



def test_lifecycle_audit_rejects_conflicting_terminal_dates_across_event_types():
    rows = [
        {
            "security_code": "600000.SH", "lifecycle_type": "listing",
            "valid_from": "1999-11-10", "valid_to": "2025-02-03",
            "source": "tqcenter", "source_record_id": "listing-1",
        },
        {
            "security_code": "600000.SH", "lifecycle_type": "delisting",
            "valid_from": "2025-02-03", "valid_to": None,
            "source": "exchange-a", "source_record_id": "delist-1",
        },
        {
            "security_code": "600000.SH", "lifecycle_type": "termination",
            "valid_from": "2025-02-04", "valid_to": None,
            "source": "exchange-b", "source_record_id": "termination-1",
        },
    ]
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["manifest-1"],
        "catalog_verified_source_manifest_ids": ["manifest-1"],
        "covered_symbols": ["SH600000"],
    }
    report = build_lifecycle_audit(
        csv_manifest=_manifest(), lifecycle_rows=rows,
        evidence=evidence, lifecycle_sha256="abc",
    )
    assert report["status"] == "coverage_gap"
    assert report["conflict_count"] == 1



def test_adjustment_audit_requires_coverage_as_of_horizon_not_just_export_end():
    evidence = {
        "source_coverage_verified": True,
        "source_manifest_ids": ["adjustment-manifest-1"],
        "catalog_verified_source_manifest_ids": ["adjustment-manifest-1"],
        "covered_symbols": ["SH600000"],
        "expected_start_date": "2020-01-01",
        "covered_through_date": "2027-01-01",
        "coverage_as_of_date": "2026-12-30",
        "conflict_count": 0,
        "unknown_terms_count": 0,
    }
    rows = [{
        "security_code": "600000.SH",
        "ex_date": "2024-06-01",
        "adjustment_factor": "1.25",
    }]
    report = build_adjustment_audit(
        csv_manifest=_manifest(), factor_rows=rows,
        evidence=evidence, factor_sha256="def",
    )
    assert report["status"] == "coverage_gap"
    assert report["source_coverage_verified"] is False
