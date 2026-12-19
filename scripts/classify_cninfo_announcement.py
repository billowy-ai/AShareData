"""Create review-only CNINFO event/date candidates from one extracted announcement."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from ashare_data.collection.cninfo_event_parser import (
    MAX_ANNOUNCEMENT_TEXT_CHARS, extract_cninfo_event_candidates,
)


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
    extraction_report = json.loads(extraction_report_path.read_text(encoding="utf-8"))
    if extraction_report.get("report_schema_version") != "1.0.0":
        raise SystemExit("unsupported CNINFO extraction report schema")
    download = extraction_report.get("download", {})
    extraction = extraction_report.get("extraction", {})
    if (download.get("announcement_id") != announcement.get("announcement_id")
            or download.get("security_code") != announcement.get("security_code")):
        raise SystemExit("PDF extraction report does not match announcement identity")
    if download.get("source_url") != announcement.get("document_url"):
        raise SystemExit("PDF extraction source URL does not match announcement metadata")
    final_url = urlparse(str(download.get("final_url", "")))
    if final_url.scheme != "https" or final_url.hostname != "static.cninfo.com.cn":
        raise SystemExit("PDF extraction report final URL is outside the CNINFO static host")
    pdf_path = Path(str(download.get("path", ""))).resolve()
    if not pdf_path.is_file():
        raise SystemExit("original CNINFO PDF is missing")
    pdf_bytes = pdf_path.read_bytes()
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    if pdf_sha != download.get("sha256") or len(pdf_bytes) != download.get("size_bytes"):
        raise SystemExit("original CNINFO PDF hash/size does not match extraction report")
    if Path(str(extraction.get("text_path", ""))).resolve() != text_path:
        raise SystemExit("text file path does not match extraction report")
    text_bytes = text_path.read_bytes()
    text = text_bytes.decode("utf-8")
    text_sha = hashlib.sha256(text_bytes).hexdigest()
    if (text_sha != extraction.get("text_sha256")
            or len(text_bytes) != extraction.get("text_size_bytes")
            or len(text) != extraction.get("text_chars")):
        raise SystemExit("extracted text hash/size does not match extraction report")
    if len(text) > args.max_text_chars:
        raise SystemExit(f"announcement text exceeds --max-text-chars={args.max_text_chars}")
    if extraction.get("status") not in {"extracted", "ocr_required"} or not isinstance(extraction.get("truncated"), bool):
        raise SystemExit("extraction report status/truncation metadata is invalid")
    announcement["document_sha256"] = pdf_sha
    announcement["document_text_sha256"] = text_sha
    announcement["document_text_status"] = extraction["status"]
    announcement["document_text_truncated"] = extraction["truncated"]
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
