"""Manual one-block TQCenter current membership smoke; block code must be verified locally."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ashare_data.collection.protocol import CollectionRequest
from ashare_data.collection.sector_membership import TQCenterSectorMembershipCollector


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect one verified local TQCenter industry/concept/style block."
    )
    parser.add_argument("--block-code", required=True)
    parser.add_argument("--taxonomy", choices=("tdx_industry", "tdx_concept", "tdx_style"), required=True)
    parser.add_argument("--snapshot-date", required=True, help="YYYY-MM-DD observation date")
    parser.add_argument(
        "--confirm-block-code-verified", action="store_true",
        help="Confirm this code was obtained from local get_sector_list and checked",
    )
    parser.add_argument("--max-members", type=int, default=1000)
    parser.add_argument("--initialize-path", default=str(Path(__file__).resolve()))
    args = parser.parse_args()

    if not args.confirm_block_code_verified:
        raise SystemExit("verify the block code against local get_sector_list before running")
    snapshot_date = date.fromisoformat(args.snapshot_date)
    if not 1 <= args.max_members <= 5000:
        raise SystemExit("--max-members must be between 1 and 5000")

    request = CollectionRequest(
        "tqcenter", "sector_membership_raw",
        f"tq-sector-smoke-{args.block_code.replace('.', '-')}-{snapshot_date:%Y%m%d}",
        parameters={
            "block_codes": [args.block_code],
            "taxonomy": args.taxonomy,
            "snapshot_date": snapshot_date.isoformat(),
            "verified_block_codes": [args.block_code],
            "max_members": args.max_members,
        },
    )
    collector = TQCenterSectorMembershipCollector(
        initialize_path=args.initialize_path,
    )
    rows = list(collector.collect(request))
    print(json.dumps({
        "source": "tqcenter",
        "endpoint": "get_stock_list_in_sector",
        "block_code": args.block_code,
        "taxonomy": args.taxonomy,
        "snapshot_date": snapshot_date.isoformat(),
        "member_count": len(rows),
        "temporal_precision": "snapshot_only",
        "historical_membership_status": "not_verified",
        "rows": rows,
        "warning": (
            "Unsupported block codes may fall back to a custom watchlist. "
            "Confirm this result matches the selected sector before storing it."
        ),
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
