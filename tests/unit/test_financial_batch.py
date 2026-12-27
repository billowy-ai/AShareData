import pytest

from ashare_data.financial_batch import (
    chunk_security_codes,
    normalize_security_codes,
    request_fingerprint,
    stable_batch_run_id,
    validate_financial_batch_checkpoint,
)


def test_security_universe_normalizes_and_rejects_duplicates():
    assert normalize_security_codes(["600000.sh", " 000001.sz "]) == (
        "600000.SH", "000001.SZ",
    )
    with pytest.raises(ValueError, match="duplicate"):
        normalize_security_codes(["600000.SH", "600000.sh"])


def test_batch_chunking_is_stable_and_validates_size():
    assert chunk_security_codes(["a", "b", "c"], 2) == [("a", "b"), ("c",)]
    with pytest.raises(ValueError, match="positive"):
        chunk_security_codes(["a"], 0)


def test_request_fingerprint_and_batch_run_id_are_deterministic():
    fingerprint = request_fingerprint({"source": "tqcenter", "fields": ["FN1"]})
    assert fingerprint == request_fingerprint({"fields": ["FN1"], "source": "tqcenter"})
    assert stable_batch_run_id("financial", fingerprint, ["600000.SH"]) == stable_batch_run_id(
        "financial", fingerprint, ["600000.SH"],
    )
    assert stable_batch_run_id("financial", fingerprint, ["600000.SH"]) != stable_batch_run_id(
        "financial", fingerprint, ["000001.SZ"],
    )


def checkpoint(fingerprint):
    return {
        "version": 1,
        "request_fingerprint": fingerprint,
        "completed_batches": [{
            "batch_id": "batch-1", "security_codes": ["600000.SH"],
            "result": {"status": "completed", "fact_count": 3},
        }],
        "completed_security_codes": ["600000.SH"],
        "failed_batch": None,
    }


def test_checkpoint_validates_completed_batch_universe_and_summary():
    fp = "abc"
    assert validate_financial_batch_checkpoint(
        checkpoint(fp), fingerprint=fp, universe=["600000.SH", "000001.SZ"],
    )["completed_security_codes"] == ["600000.SH"]


def test_checkpoint_rejects_changed_request_and_overlapping_batch_codes():
    fp = "abc"
    with pytest.raises(ValueError, match="fingerprint"):
        validate_financial_batch_checkpoint(
            checkpoint(fp), fingerprint="changed", universe=["600000.SH"],
        )
    invalid = checkpoint(fp)
    invalid["completed_batches"].append({
        "batch_id": "batch-2", "security_codes": ["600000.SH"],
        "result": {"status": "completed"},
    })
    with pytest.raises(ValueError, match="repeats"):
        validate_financial_batch_checkpoint(
            invalid, fingerprint=fp, universe=["600000.SH"],
        )


def test_checkpoint_rejects_inconsistent_completed_security_summary():
    invalid = checkpoint("abc")
    invalid["completed_security_codes"] = []
    with pytest.raises(ValueError, match="summary mismatch"):
        validate_financial_batch_checkpoint(
            invalid, fingerprint="abc", universe=["600000.SH"],
        )


def test_checkpoint_validates_failed_batch_error_and_non_overlap():
    invalid = checkpoint("abc")
    invalid["failed_batch"] = {
        "batch_id": "failed", "security_codes": ["000001.SZ"], "error": "provider timeout",
    }
    assert validate_financial_batch_checkpoint(
        invalid, fingerprint="abc", universe=["600000.SH", "000001.SZ"],
    )["failed_batch"]["error"] == "provider timeout"
    invalid["failed_batch"]["security_codes"] = ["600000.SH"]
    with pytest.raises(ValueError, match="overlaps"):
        validate_financial_batch_checkpoint(
            invalid, fingerprint="abc", universe=["600000.SH", "000001.SZ"],
        )
