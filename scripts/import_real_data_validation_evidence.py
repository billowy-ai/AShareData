"""Import bounded RT evidence references without changing ledger statuses."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ashare_data.real_data_validation import load_real_data_validation_ledger
from ashare_data.validation_evidence import register_validation_evidence
from ashare_data.metadata import MetadataCatalog


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="metadata/catalog.duckdb")
    parser.add_argument("--ledger", default="docs/real-data-validation-plan.md")
    parser.add_argument("--input", required=True, help="Bounded evidence package JSON")
    parser.add_argument("--evidence-base-dir",
                        help="Evidence bundle root (defaults to the directory containing --input)")
    args = parser.parse_args()
    ledger = load_real_data_validation_ledger(args.ledger)
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    with MetadataCatalog(args.catalog) as catalog:
        evidence_base_dir = (Path(args.evidence_base_dir).resolve() if args.evidence_base_dir
                             else Path(args.input).resolve().parent)
        result = register_validation_evidence(
            catalog, payload, ledger, evidence_base_dir=evidence_base_dir
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
