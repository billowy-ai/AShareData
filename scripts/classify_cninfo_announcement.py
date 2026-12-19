"""Create review-only CNINFO event/date candidates from one extracted announcement."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ashare_data.collection.cninfo_event_parser import (
    MAX_ANNOUNCEMENT_TEXT_CHARS, extract_cninfo_event_candidates,
)
from ashare_data.collection.cninfo_documents import verify_cninfo_extraction_package


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--announcement-json", required=True,
                        help="One normalized security_event_announcements record")
    parser.add_argument("--text-file", required=True, help="Extracted UTF-8 announcement text")
    parser.add_argument("--extraction-report", required=True, help="PDF/text extraction report JSON")
    parser.add_argument("--output", required=True, help="New candidate JSON path; existing files are not overwritten")
    parser.add_argument("--context-chars", type=int, default=60)
    parser.add_argument("--max-text-chars", type=int, default=MAX_ANNOUNCEMENT_TEXT_CHARS)
    args = parser.parse_args()

    announcement_path = Path(args.announcement_json).resolve()
    text_path = Path(args.text_file).resolve()
    output_path = Path(args.output).resolve()
    if output_path.exists():
        raise SystemExit(f"refusing to overwrite existing candidate output: {output_path}")
    if not 1 <= args.max_text_chars <= MAX_ANNOUNCEMENT_TEXT_CHARS:
        raise SystemExit(f"--max-text-chars must be between 1 and {MAX_ANNOUNCEMENT_TEXT_CHARS}")
    announcement = json.loads(announcement_path.read_text(encoding="utf-8"))
    extraction_report_path = Path(args.extraction_report).resolve()
    announcement, text, _extraction_report = verify_cninfo_extraction_package(
        announcement, text_path, extraction_report_path,
    )
    if len(text) > args.max_text_chars:
        raise SystemExit(f"announcement text exceeds --max-text-chars={args.max_text_chars}")
    result = extract_cninfo_event_candidates(
        announcement, text, context_chars=args.context_chars,
    )
    result["parser_schema_version"] = "1.0.0"
    result["parsed_at"] = datetime.now(timezone.utc).isoformat()
    result["input_announcement_path"] = str(announcement_path)
    result["input_text_path"] = str(text_path)
    result["input_extraction_report_path"] = str(extraction_report_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(output_path),
        "candidate_event_count": len(result["candidate_events"]),
        "date_evidence_count": len(result["date_evidence"]),
        "classification_status": result["classification_status"],
        "requires_manual_review": result["requires_manual_review"],
        "no_automatic_event_publish": True,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
