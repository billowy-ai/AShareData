"""TQCenter current sector-membership snapshot RAW adapter.

Only block codes explicitly verified by the caller against the local
get_sector_list result are accepted. The provider may return a custom watchlist
for unsupported block codes, so this adapter never discovers or guesses codes.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest


_TAXONOMIES = {"tdx_industry", "tdx_concept", "tdx_style"}


def _require_current_snapshot(snapshot_date):
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    if snapshot_date != today:
        raise ValueError("native TQCenter sector membership is current-only; snapshot_date must be today in Asia/Shanghai")


def _records(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if getattr(payload, "empty", False):
        return []
    if hasattr(payload, "to_dict"):
        payload = payload.to_dict(orient="records")
    if isinstance(payload, (str, bytes, Mapping)):
        raise TypeError("TQCenter sector members must be a list of code/name records")
    rows = list(payload)
    if any(not isinstance(row, Mapping) for row in rows):
        raise TypeError("TQCenter sector member rows must be mappings")
    return [dict(row) for row in rows]


def _canonical_member_code(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", value.strip().upper()):
        raise ValueError(f"invalid A-share member code from TQCenter: {value!r}")
    base, exchange = value.strip().upper().rsplit(".", 1)
    return security_code(base, exchange)


def fetch_tqcenter_sector_members(
    get_stock_list_in_sector: Callable[..., Any],
    block_code: str,
    *,
    taxonomy: str,
    snapshot_date: date,
    verified_block_codes,
    max_members: int = 5000,
) -> list[dict[str, Any]]:
    """Fetch one verified block as a snapshot; never infer effective intervals."""
    if not callable(get_stock_list_in_sector):
        raise TypeError("get_stock_list_in_sector must be callable")
    if taxonomy not in _TAXONOMIES:
        raise ValueError(f"taxonomy must be one of {sorted(_TAXONOMIES)}")
    if type(snapshot_date) is not date:
        raise TypeError("snapshot_date must be datetime.date")
    if not isinstance(block_code, str) or not block_code.strip():
        raise ValueError("block_code must be explicit and non-empty")
    block_code = block_code.strip().upper()
    verified = {str(code).strip().upper() for code in verified_block_codes}
    if block_code not in verified:
        raise ValueError(
            "block_code must be pre-verified against local TQCenter get_sector_list"
        )
    if (isinstance(max_members, bool) or not isinstance(max_members, int)
            or not 1 <= max_members <= 10000):
        raise ValueError("max_members must be between 1 and 10000")

    payload = get_stock_list_in_sector(
        block_code=block_code, block_type=0, list_type=1,
    )
    rows = _records(payload)
    if not rows:
        raise ValueError(
            f"TQCenter returned no members for {block_code}; verify the block code and taxonomy"
        )
    if len(rows) > max_members:
        raise ValueError(f"TQCenter returned more than {max_members} members for {block_code}")

    output, seen = [], set()
    for row in rows:
        code = _canonical_member_code(row.get("Code"))
        name = row.get("Name")
        if name is None or not str(name).strip():
            raise ValueError(f"TQCenter member {code} has no Name")
        if code in seen:
            raise ValueError(f"TQCenter returned duplicate member {code} in {block_code}")
        seen.add(code)
        output.append({
            "taxonomy": taxonomy,
            "block_code": block_code,
            "snapshot_date": snapshot_date.isoformat(),
            "security_code": code,
            "security_name": str(name).strip(),
            "temporal_precision": "snapshot_only",
            "source_endpoint": "get_stock_list_in_sector",
            "source_payload": row,
        })
    return output


class TQCenterSectorMembershipCollector(BaseCollector):
    """RAW collector for explicit, pre-verified current TQCenter sector blocks."""

    source_id = "tqcenter"
    dataset_name = "sector_membership_raw"

    def __init__(self, get_stock_list_in_sector=None, *, initialize_path=None):
        self.get_stock_list_in_sector = get_stock_list_in_sector
        self.initialize_path = initialize_path

    def collect(self, request: CollectionRequest):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match TQCenter sector-membership collector")
        params = request.parameters
        block_codes = params.get("block_codes")
        if isinstance(block_codes, (str, bytes)) or not isinstance(block_codes, (list, tuple)):
            raise TypeError("block_codes must be a list or tuple")
        if not block_codes or not 1 <= len(block_codes) <= 10:
            raise ValueError("sector request requires 1..10 explicit block_codes")
        block_codes = [str(code).strip().upper() for code in block_codes]
        if len(set(block_codes)) != len(block_codes):
            raise ValueError("sector request contains duplicate block_codes")
        taxonomy = params.get("taxonomy")
        snapshot_date = params.get("snapshot_date")
        if isinstance(snapshot_date, str):
            snapshot_date = date.fromisoformat(snapshot_date)
        verified = params.get("verified_block_codes", ())
        if isinstance(verified, (str, bytes)):
            raise TypeError("verified_block_codes must be a list or tuple")
        fetch = self.get_stock_list_in_sector
        if fetch is None:
            _require_current_snapshot(snapshot_date)
            from .tqcenter_client import get_tqcenter_client
            fetch = get_tqcenter_client(self.initialize_path or __file__).get_stock_list_in_sector
        max_members = params.get("max_members", 5000)
        return [
            row
            for block_code in block_codes
            for row in fetch_tqcenter_sector_members(
                fetch, block_code, taxonomy=taxonomy,
                snapshot_date=snapshot_date,
                verified_block_codes=verified, max_members=max_members,
            )
        ]


def native_tqcenter_sector_fetcher(
    *, taxonomy: str, snapshot_date: date, verified_block_codes,
    initialize_path=None, max_members: int = 5000,
):
    """Create a verified native fetcher compatible with industry/concept pipelines."""
    from .tqcenter_client import get_tqcenter_client

    _require_current_snapshot(snapshot_date)
    tq = get_tqcenter_client(initialize_path or __file__)
    verified = tuple(verified_block_codes)

    def fetch_one(block_code: str):
        rows = fetch_tqcenter_sector_members(
            tq.get_stock_list_in_sector, block_code,
            taxonomy=taxonomy, snapshot_date=snapshot_date,
            verified_block_codes=verified, max_members=max_members,
        )
        return [
            {"Code": row["security_code"], "Name": row["security_name"]}
            for row in rows
        ]

    return fetch_one
