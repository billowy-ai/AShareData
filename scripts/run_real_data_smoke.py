"""Run one strictly bounded manual real-data smoke and write a D2 evidence package."""
from __future__ import annotations

import argparse
import json
from datetime import date

from ashare_data.smoke import run_bounded_real_data_smoke


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-id", required=True,
                        choices=("RT-007", "RT-008", "RT-017", "RT-018", "RT-032", "RT-033"))
    parser.add_argument("--start-date", required=True, type=date.fromisoformat)
    parser.add_argument("--end-date", required=True, type=date.fromisoformat)
    parser.add_argument("--security-code", help="Required for RT-017 / RT-018; exactly one security")
    parser.add_argument("--index-code", help="Required for RT-032 / RT-033; exactly one index")
    parser.add_argument("--max-rows", type=int, default=10)
    parser.add_argument("--output-dir", default="metadata/real_data_smoke")
    args = parser.parse_args()
    report = run_bounded_real_data_smoke(
        test_id=args.test_id, start_date=args.start_date, end_date=args.end_date,
        security_code=args.security_code, index_code=args.index_code,
        max_rows=args.max_rows, output_dir=args.output_dir,
    )
    print(json.dumps({
        "test_id": report["test_id"], "status": report["status"],
        "provider": report["provider"], "api": report["api"],
        "raw_rows": report["raw_row_count"], "normalized_rows": report["normalized_row_count"],
        "evidence_path": report["evidence_path"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
