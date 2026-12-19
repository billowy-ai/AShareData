"""Apply explicit human decisions to CNINFO event candidates; does not publish to Catalog."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from ashare_data.collection.cninfo_event_review import approve_cninfo_event_candidates


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-json", required=True)
    parser.add_argument("--review-json", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    output = Path(args.output).resolve()
    if output.exists():
        raise SystemExit(f"refusing to overwrite existing approved event output: {output}")
    candidates = json.loads(Path(args.candidate_json).read_text(encoding="utf-8"))
    review = json.loads(Path(args.review_json).read_text(encoding="utf-8"))
    result = approve_cninfo_event_candidates(candidates, review)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, default=_json_default) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(output), "review_id": result["review_id"],
        "approved_event_count": result["approved_event_count"],
        "published": False, "ready_for_catalog_import": result["ready_for_catalog_import"],
        "no_automatic_event_publish": True,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
