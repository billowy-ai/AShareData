"""Generate a metadata-only data health report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ashare_data.metadata import MetadataCatalog
from ashare_data.health import analyze_data_health, write_health_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="metadata/catalog.duckdb")
    parser.add_argument("--output", default="metadata/health_reports/latest.json")
    parser.add_argument("--freshness-days", type=int, default=7)
    parser.add_argument("--reliability-window-days", type=int, default=30)
    parser.add_argument("--weights-json", help="Optional JSON object overriding dimension weights")
    args = parser.parse_args()
    weights = json.loads(args.weights_json) if args.weights_json else None
    with MetadataCatalog(args.catalog) as catalog:
        report = analyze_data_health(catalog, freshness_days=args.freshness_days,
                                     reliability_window_days=args.reliability_window_days, weights=weights)
    target = write_health_report(report, args.output)
    print(json.dumps({"status": report["status"], "score": report["aggregate_score"],
                      "coverage": report["coverage"], "report": str(target)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
