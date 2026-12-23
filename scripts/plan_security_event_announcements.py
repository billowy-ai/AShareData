"""Create a deterministic, bounded CNINFO announcement-query plan."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ashare_data.security_event_planning import plan_cninfo_announcement_queries


def _read_codes(path: Path):
    values = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            values.extend(item.strip().upper() for item in line.split(",") if item.strip())
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-codes-file", type=Path, required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--categories", default="风险提示,特别处理和退市,退市整理期")
    parser.add_argument("--window-days", type=int, default=7)
    parser.add_argument("--max-requests", type=int, default=100000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    plan = plan_cninfo_announcement_queries(
        _read_codes(args.security_codes_file),
        date.fromisoformat(args.start_date), date.fromisoformat(args.end_date),
        categories=tuple(item.strip() for item in args.categories.split(",") if item.strip()),
        window_days=args.window_days, max_requests=args.max_requests,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps({
        "status": "planned", "security_count": plan["security_count"],
        "window_count": plan["window_count"], "request_count": plan["request_count"],
        "execution_status": plan["execution_status"],
        "coverage_complete": plan["coverage_complete"], "output": str(args.output),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
