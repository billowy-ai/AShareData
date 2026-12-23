from datetime import date

import pytest

from scripts.collect_daily_bars import (
    _batch_run_id, _batches, _checkpoint_fingerprint, _load_checkpoint, _write_checkpoint,
)


def _fingerprint(codes=("600000.SH", "000001.SZ")):
    return _checkpoint_fingerprint(
        source="tqcenter", codes=tuple(codes), start=date(2020, 1, 1),
        end=date(2026, 12, 22),
        columns={"trade_date": "trade_date", "close": "close"},
        volume_unit="share", turnover_unit="10k_CNY", code_version="test",
    )


def test_batches_are_deterministic_and_bounded():
    assert _batches(("A.SH", "B.SZ", "C.SZ", "D.SH", "E.BJ"), 2) == (
        ("A.SH", "B.SZ"), ("C.SZ", "D.SH"), ("E.BJ",),
    )


@pytest.mark.parametrize("size", [0, -1])
def test_batches_reject_non_positive_size(size):
    with pytest.raises(ValueError, match="positive"):
        _batches(("600000.SH",), size)


def test_checkpoint_round_trip_and_resume(tmp_path):
    path = tmp_path / "state" / "checkpoint.json"
    codes = ("600000.SH", "000001.SZ")
    state = _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=codes)
    state["completed_codes"] = ["600000.SH"]
    state["published_batches"] = [{
        "run_id": "batch-600000",
        "security_codes": ["600000.SH"],
        "quality_passed": True,
        "raw_row_count": 2,
        "normalized_row_count": 2,
    }]
    state["failed_codes"] = {"000001.SZ": {"error_type": "TimeoutError", "error": "timeout"}}
    _write_checkpoint(path, state)

    restored = _load_checkpoint(path, resume=True, fingerprint=_fingerprint(), codes=codes)
    assert restored["completed_codes"] == ["600000.SH"]
    assert set(restored["failed_codes"]) == {"000001.SZ"}


def test_checkpoint_refuses_overwrite_without_resume(tmp_path):
    path = tmp_path / "checkpoint.json"
    state = _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=("600000.SH", "000001.SZ"))
    _write_checkpoint(path, state)
    with pytest.raises(ValueError, match="--resume"):
        _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=("600000.SH", "000001.SZ"))


def test_checkpoint_refuses_changed_request(tmp_path):
    path = tmp_path / "checkpoint.json"
    codes = ("600000.SH", "000001.SZ")
    _write_checkpoint(path, _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=codes))
    with pytest.raises(ValueError, match="does not match"):
        _load_checkpoint(
            path, resume=True, fingerprint=_fingerprint(("600000.SH",)), codes=("600000.SH",),
        )


def test_resume_requires_existing_checkpoint(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        _load_checkpoint(
            tmp_path / "missing.json", resume=True, fingerprint=_fingerprint(),
            codes=("600000.SH", "000001.SZ"),
        )


def test_checkpoint_rejects_state_for_another_universe(tmp_path):
    path = tmp_path / "checkpoint.json"
    codes = ("600000.SH", "000001.SZ")
    state = _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=codes)
    state["completed_codes"] = ["300750.SZ"]
    _write_checkpoint(path, state)
    with pytest.raises(ValueError, match="outside the requested universe"):
        _load_checkpoint(path, resume=True, fingerprint=_fingerprint(), codes=codes)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda state: state.update(completed_codes=["600000.SH", "600000.SH"]), "invalid state structure"),
        (lambda state: state.update(completed_codes=["600000.SH"], failed_codes={"600000.SH": {"error_type": "TimeoutError", "error": "x"}}), "both completed and failed"),
        (lambda state: state.update(failed_codes={"000001.SZ": {"error_type": 1, "error": "x"}}), "invalid failure record"),
        (lambda state: state.update(published_batches=[{"run_id": "batch", "security_codes": ["600000.SH"], "quality_passed": True}]), "do not match completed securities"),
        (lambda state: state.update(published_batches=[{"run_id": "batch", "security_codes": ["600000.SH"], "quality_passed": "yes"}]), "invalid published batch record"),
        (lambda state: state.update(version=2), "unsupported version"),
    ],
)
def test_checkpoint_rejects_corrupt_or_inconsistent_state(tmp_path, mutate, message):
    path = tmp_path / "checkpoint.json"
    codes = ("600000.SH", "000001.SZ")
    state = _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=codes)
    mutate(state)
    _write_checkpoint(path, state)
    with pytest.raises(ValueError, match=message):
        _load_checkpoint(path, resume=True, fingerprint=_fingerprint(), codes=codes)


def test_checkpoint_accepts_consistent_published_and_failed_state(tmp_path):
    path = tmp_path / "checkpoint.json"
    codes = ("600000.SH", "000001.SZ")
    state = _load_checkpoint(path, resume=False, fingerprint=_fingerprint(), codes=codes)
    state["completed_codes"] = ["600000.SH"]
    state["published_batches"] = [{
        "run_id": "batch-a", "security_codes": ["600000.SH"],
        "quality_passed": True,
    }]
    state["failed_codes"] = {
        "000001.SZ": {"error_type": "TimeoutError", "error": "timeout"},
    }
    _write_checkpoint(path, state)
    restored = _load_checkpoint(path, resume=True, fingerprint=_fingerprint(), codes=codes)
    assert restored["completed_codes"] == ["600000.SH"]
    assert set(restored["failed_codes"]) == {"000001.SZ"}


def test_checkpoint_fingerprint_covers_provider_and_row_limit():
    baseline = _checkpoint_fingerprint(
        source="tqcenter", codes=("600000.SH",), start=date(2020, 1, 1),
        end=date(2026, 12, 22), columns={"close": "close"},
        volume_unit="share", turnover_unit="10k_CNY", code_version="test",
        provider_identity="native-tqcenter", max_rows=None,
    )
    changed_provider = _checkpoint_fingerprint(
        source="tqcenter", codes=("600000.SH",), start=date(2020, 1, 1),
        end=date(2026, 12, 22), columns={"close": "close"},
        volume_unit="share", turnover_unit="10k_CNY", code_version="test",
        provider_identity="custom.module:fetch", max_rows=None,
    )
    changed_limit = _checkpoint_fingerprint(
        source="tqcenter", codes=("600000.SH",), start=date(2020, 1, 1),
        end=date(2026, 12, 22), columns={"close": "close"},
        volume_unit="share", turnover_unit="10k_CNY", code_version="test",
        provider_identity="native-tqcenter", max_rows=1000,
    )
    assert baseline != changed_provider
    assert baseline != changed_limit


def test_batch_run_ids_are_deterministic_unique_and_bounded():
    long_base = "x" * 80
    first = _batch_run_id(long_base, ("600000.SH",))
    second = _batch_run_id(long_base, ("000001.SZ",))
    assert first == _batch_run_id(long_base, ("600000.SH",))
    assert first != second
    assert len(first) <= 80
