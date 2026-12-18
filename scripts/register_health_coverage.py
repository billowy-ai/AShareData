"""Register explicitly measured coverage denominators and observations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ashare_data.coverage import load_coverage_benchmarks, register_coverage_evidence
from ashare_data.metadata import MetadataCatalog


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="metadata/catalog.duckdb")
    parser.add_argument("--benchmarks", default="configs/health/coverage-benchmarks.json")
    parser.add_argument("--input", required=True, help="JSON with evidence-backed targets and observations")
    args = parser.parse_args()
    definitions = load_coverage_benchmarks(args.benchmarks)
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    with MetadataCatalog(args.catalog) as catalog:
        result = register_coverage_evidence(catalog, payload, definitions)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
