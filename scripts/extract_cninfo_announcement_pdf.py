"""Download and inspect one CNINFO announcement PDF; no OCR or event inference."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from ashare_data.security_master import security_code
from ashare_data.collection.cninfo_documents import (
    DEFAULT_MAX_PAGES, DEFAULT_MAX_PDF_BYTES, DEFAULT_MAX_TEXT_CHARS,
    download_cninfo_announcement_pdf, extract_cninfo_pdf_text,
    write_cninfo_extraction_report,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="CNINFO static PDF URL")
    parser.add_argument("--announcement-id", required=True)
    parser.add_argument("--security-code", required=True, help="Canonical CODE.SH/SZ/BJ")
    parser.add_argument("--raw-root", default="data/raw/cninfo/announcement_documents")
    parser.add_argument("--derived-root", default="data/derived/events/announcement_text")
    parser.add_argument("--report-root", default="metadata/document_extraction_reports")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_PDF_BYTES)
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    parser.add_argument("--max-text-chars", type=int, default=DEFAULT_MAX_TEXT_CHARS)
    args = parser.parse_args()

    try:
        base, exchange = args.security_code.strip().upper().rsplit(".", 1)
        canonical_code = security_code(base, exchange)
    except (ValueError, TypeError) as exc:
        raise SystemExit(f"--security-code must be canonical CODE.SH/SZ/BJ: {exc}") from exc
    announcement_id = args.announcement_id.strip()
    if not announcement_id:
        raise SystemExit("--announcement-id must be non-empty")

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", announcement_id):
        raise SystemExit("--announcement-id must be a safe 1..128 character identifier")
    pdf_path = Path(args.raw_root).resolve() / announcement_id / "announcement.pdf"
    text_path = Path(args.derived_root).resolve() / args.announcement_id / "announcement.txt"
    report_path = Path(args.report_root).resolve() / args.announcement_id / "extraction-report.json"
    existing = [path.name for path in (pdf_path, text_path, report_path) if path.exists()]
    if existing:
        raise SystemExit(f"refusing to overwrite existing output artifacts: {existing}")

    download = download_cninfo_announcement_pdf(
        args.url, pdf_path, max_bytes=args.max_bytes,
    )
    download["announcement_id"] = announcement_id
    download["security_code"] = canonical_code
    extraction = extract_cninfo_pdf_text(
        pdf_path, max_pages=args.max_pages, max_text_chars=args.max_text_chars,
    )
    text_bytes = extraction["text"].encode("utf-8")
    text_path.parent.mkdir(parents=True, exist_ok=True)
    text_path.write_bytes(text_bytes)
    extraction["text_path"] = str(text_path)
    extraction["text_sha256"] = hashlib.sha256(text_bytes).hexdigest()
    extraction["text_size_bytes"] = len(text_bytes)
    write_cninfo_extraction_report(download, extraction, report_path)
    print(json.dumps({
        "pdf_path": str(pdf_path), "pdf_sha256": download["sha256"],
        "pdf_size_bytes": download["size_bytes"], "text_path": str(text_path),
        "text_sha256": extraction["text_sha256"], "text_chars": extraction["text_chars"],
        "page_count": extraction["page_count"], "pages_extracted": extraction["pages_extracted"],
        "status": extraction["status"], "truncated": extraction["truncated"],
        "report_path": str(report_path),
        "interpretation": "Text extraction only; no event type or effective date inferred.",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
