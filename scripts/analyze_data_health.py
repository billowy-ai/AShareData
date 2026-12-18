"""Generate a metadata-only data health report."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

from ashare_data.metadata import MetadataCatalog
from ashare_data.health import analyze_data_health, audit_pit_records, write_health_report
from ashare_data.real_data_validation import load_real_data_validation_ledger


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="metadata/catalog.duckdb")
    parser.add_argument("--output", default="metadata/health_reports/latest.json")
    parser.add_argument("--freshness-days", type=int, default=7)
    parser.add_argument("--reliability-window-days", type=int, default=30)
    parser.add_argument("--weights-json", help="Optional JSON object overriding dimension weights")
    parser.add_argument("--pit-audit-json", help="Optional bounded PIT audit input JSON")
    parser.add_argument("--pit-dataset", help="Dataset name for PIT audit findings")
    parser.add_argument("--validation-ledger", default="docs/real-data-validation-plan.md",
                        help="Authoritative RT validation ledger Markdown")
    args = parser.parse_args()
    weights = json.loads(args.weights_json) if args.weights_json else None
    with MetadataCatalog(args.catalog) as catalog:
        if args.pit_audit_json:
            if not args.pit_dataset:
                parser.error("--pit-dataset is required with --pit-audit-json")
            payload = json.loads(Path(args.pit_audit_json).read_text(encoding="utf-8"))
            audit = audit_pit_records(
                payload["records"], as_of_date=date.fromisoformat(payload["as_of_date"]),
                knowledge_cutoff=datetime.fromisoformat(payload["knowledge_cutoff"]),
            )
            checked_at = datetime.now(timezone.utc)
            for finding in audit["findings"]:
                catalog.record_health_pit_finding(
                    dataset_name=args.pit_dataset, finding_type=finding["finding_type"],
                    severity=finding["severity"], finding_count=finding["finding_count"],
                    checked_at=checked_at, evidence={"audit": audit, "examples": finding["examples"]},
                )
        ledger = load_real_data_validation_ledger(args.validation_ledger) if args.validation_ledger else None
        report = analyze_data_health(catalog, freshness_days=args.freshness_days,
                                     reliability_window_days=args.reliability_window_days, weights=weights,
                                     validation_ledger=ledger)
    target = write_health_report(report, args.output)
    print(json.dumps({"status": report["status"], "score": report["aggregate_score"],
                      "coverage": report["coverage"], "report": str(target)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
