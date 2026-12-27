"""Deterministic security batching and checkpoint validation for financial collection."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping, Sequence


def normalize_security_codes(values: Iterable[str]) -> tuple[str, ...]:
    result = []
    for value in values:
        if not isinstance(value, str):
            raise TypeError("security codes must be strings")
        code = value.strip().upper()
        if code and not code.startswith("#"):
            result.append(code)
    if not result:
        raise ValueError("security universe must not be empty")
    if len(set(result)) != len(result):
        raise ValueError("security universe contains duplicate codes")
    return tuple(result)


def chunk_security_codes(codes: Sequence[str], batch_size: int) -> list[tuple[str, ...]]:
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if not codes:
        raise ValueError("security codes must not be empty")
    return [tuple(codes[index:index + batch_size]) for index in range(0, len(codes), batch_size)]


def request_fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def stable_batch_run_id(prefix: str, fingerprint: str, codes: Sequence[str]) -> str:
    if not prefix or not prefix.strip():
        raise ValueError("run-id prefix must be non-empty")
    digest = request_fingerprint({"fingerprint": fingerprint, "security_codes": list(codes)})[:16]
    return f"{prefix.strip()}-{digest}"


def validate_financial_batch_checkpoint(
    checkpoint: Mapping[str, Any], *,
    fingerprint: str, universe: Sequence[str],
) -> dict[str, Any]:
    if not isinstance(checkpoint, Mapping) or checkpoint.get("version") != 1:
        raise ValueError("unsupported financial checkpoint version")
    if checkpoint.get("request_fingerprint") != fingerprint:
        raise ValueError("financial checkpoint request fingerprint mismatch")
    universe_set = set(universe)
    completed = checkpoint.get("completed_batches")
    failed = checkpoint.get("failed_batch")
    if not isinstance(completed, list):
        raise ValueError("financial checkpoint completed_batches must be a list")
    seen_codes: set[str] = set()
    seen_ids: set[str] = set()
    for item in completed:
        if not isinstance(item, Mapping):
            raise ValueError("financial completed batch must be an object")
        batch_id, codes, result = item.get("batch_id"), item.get("security_codes"), item.get("result")
        if not isinstance(batch_id, str) or not batch_id or batch_id in seen_ids:
            raise ValueError("financial checkpoint contains invalid/duplicate batch_id")
        if not isinstance(codes, list) or not codes or any(code not in universe_set for code in codes):
            raise ValueError("financial checkpoint batch has invalid security_codes")
        if len(set(codes)) != len(codes) or seen_codes.intersection(codes):
            raise ValueError("financial checkpoint repeats a security code")
        if not isinstance(result, Mapping) or result.get("status") not in {"completed", "no_source_rows"}:
            raise ValueError("financial completed batch has invalid result")
        seen_ids.add(batch_id)
        seen_codes.update(codes)
    if failed is not None:
        if not isinstance(failed, Mapping):
            raise ValueError("financial failed_batch must be an object or null")
        codes = failed.get("security_codes")
        if not isinstance(codes, list) or not codes or any(code not in universe_set for code in codes):
            raise ValueError("financial failed batch has invalid security_codes")
        if seen_codes.intersection(codes):
            raise ValueError("financial failed batch overlaps completed batches")
        if not isinstance(failed.get("error"), str) or not failed["error"]:
            raise ValueError("financial failed batch requires error")
    summary = checkpoint.get("completed_security_codes")
    if not isinstance(summary, list) or any(not isinstance(code, str) for code in summary):
        raise ValueError("financial checkpoint completed_security_codes must be a string list")
    if len(set(summary)) != len(summary) or any(code not in universe_set for code in summary):
        raise ValueError("financial checkpoint completed security summary is invalid")
    if seen_codes != set(summary):
        raise ValueError("financial checkpoint completed security summary mismatch")
    return dict(checkpoint)
