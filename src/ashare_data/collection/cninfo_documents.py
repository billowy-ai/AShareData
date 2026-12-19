"""Bounded CNINFO PDF download and text extraction; no OCR or event inference."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_MAX_PDF_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_PAGES = 100
DEFAULT_MAX_TEXT_CHARS = 2_000_000
_ALLOWED_HOST = "static.cninfo.com.cn"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AShareData/1.0)",
    "Referer": "https://www.cninfo.com.cn/",
    "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.1",
}


def _validate_cninfo_document_url(url: str) -> None:
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname != _ALLOWED_HOST
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError("CNINFO PDF URL must use HTTPS on static.cninfo.com.cn")


def download_cninfo_announcement_pdf(
    url: str,
    output_path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    timeout: float = 15.0,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Download one CNINFO PDF with a strict byte cap, one request and no retries."""
    _validate_cninfo_document_url(url)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= DEFAULT_MAX_PDF_BYTES:
        raise ValueError(f"max_bytes must be between 1 and {DEFAULT_MAX_PDF_BYTES}")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 60:
        raise ValueError("timeout must be greater than 0 and at most 60 seconds")
    opener = opener or urlopen
    request = Request(url, headers=_HEADERS, method="GET")
    target = Path(output_path).resolve()
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing CNINFO PDF: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    digest = hashlib.sha256()
    size = 0
    declared_size = None
    prefix = bytearray()
    try:
        with opener(request, timeout=float(timeout)) as response:
            final_url = response.geturl()
            _validate_cninfo_document_url(final_url)
            content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
            if content_type and content_type not in {"application/pdf", "application/octet-stream"}:
                raise ValueError(f"CNINFO document response has unexpected content type: {content_type}")
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    declared_size = int(content_length)
                except (TypeError, ValueError) as exc:
                    raise ValueError("CNINFO PDF Content-Length is invalid") from exc
                if declared_size < 0 or declared_size > max_bytes:
                    raise ValueError(f"CNINFO PDF exceeds max_bytes={max_bytes}")
            fd, temp_name = tempfile.mkstemp(prefix=".cninfo-pdf.", suffix=".tmp", dir=target.parent)
            with os.fdopen(fd, "wb") as stream:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"CNINFO PDF exceeds max_bytes={max_bytes}")
                    if len(prefix) < 8:
                        prefix.extend(chunk[:8 - len(prefix)])
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
        if declared_size is not None and size != declared_size:
            raise ValueError("CNINFO PDF byte count does not match Content-Length")
        if not bytes(prefix).startswith(b"%PDF-"):
            raise ValueError("CNINFO document payload is not a PDF")
        os.replace(temp_name, target)
        temp_name = None
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
    return {
        "source_url": url, "final_url": final_url, "path": str(target),
        "sha256": digest.hexdigest(), "size_bytes": size,
        "content_type": content_type or None,
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "request_count": 1, "reused": False,
    }


def extract_cninfo_pdf_text(
    pdf_path: str | Path,
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_text_chars: int = DEFAULT_MAX_TEXT_CHARS,
    reader_factory: Callable[[str | Path], Any] | None = None,
) -> dict[str, Any]:
    """Extract bounded text with pypdf; scanned/image-only PDFs are flagged for OCR."""
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= DEFAULT_MAX_PAGES:
        raise ValueError(f"max_pages must be between 1 and {DEFAULT_MAX_PAGES}")
    if (isinstance(max_text_chars, bool) or not isinstance(max_text_chars, int)
            or not 1 <= max_text_chars <= DEFAULT_MAX_TEXT_CHARS):
        raise ValueError(f"max_text_chars must be between 1 and {DEFAULT_MAX_TEXT_CHARS}")
    path = Path(pdf_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    if reader_factory is None:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("pypdf is required for CNINFO PDF text extraction") from exc
        reader_factory = PdfReader
    reader = reader_factory(path)
    page_count = len(reader.pages)
    if page_count < 1:
        raise ValueError("CNINFO PDF has no pages")
    selected_pages = min(page_count, max_pages)
    chunks, char_count, pages_read = [], 0, 0
    for index in range(selected_pages):
        remaining = max_text_chars - char_count
        if remaining <= 0:
            break
        page_text = reader.pages[index].extract_text() or ""
        pages_read += 1
        if not isinstance(page_text, str):
            raise TypeError(f"PDF page {index + 1} extractor returned non-text")
        clipped = page_text[:remaining]
        chunks.append(clipped)
        char_count += len(clipped)
    text = "\n\n".join(chunks)
    normalized_length = len("".join(text.split()))
    status = "ocr_required" if normalized_length < 30 else "extracted"
    return {
        "path": str(path), "page_count": page_count, "pages_extracted": pages_read,
        "text": text, "text_chars": len(text), "non_whitespace_chars": normalized_length,
        "truncated": page_count > pages_read or char_count >= max_text_chars,
        "status": status, "extractor": "pypdf",
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }


def write_cninfo_extraction_report(
    download: dict[str, Any], extraction: dict[str, Any], output_path: str | Path,
) -> Path:
    """Write a compact, machine-readable extraction report without embedding full PDF text."""
    report = {
        "report_schema_version": "1.0.0",
        "download": {key: value for key, value in download.items() if key != "text"},
        "extraction": {key: value for key, value in extraction.items() if key != "text"},
        "interpretation": "Announcement metadata/text only; no event type or effective date inferred.",
    }
    path = Path(output_path)
    if path.exists():
        raise FileExistsError(f"refusing to overwrite extraction report: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")
    return path


def verify_cninfo_extraction_package(
    announcement: dict[str, Any],
    text_path: str | Path,
    report_path: str | Path,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Verify PDF/text artifacts and bind them to one announcement before parsing."""
    if not isinstance(announcement, dict):
        raise TypeError("announcement metadata must be an object")
    report_file = Path(report_path).resolve()
    text_file = Path(text_path).resolve()
    if not report_file.is_file() or report_file.stat().st_size > 1_000_000:
        raise ValueError("CNINFO extraction report is missing or exceeds 1 MiB")
    report = json.loads(report_file.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("report_schema_version") != "1.0.0":
        raise ValueError("unsupported CNINFO extraction report schema")
    download, extraction = report.get("download"), report.get("extraction")
    if not isinstance(download, dict) or not isinstance(extraction, dict):
        raise ValueError("CNINFO extraction report is missing download/extraction metadata")
    if (download.get("announcement_id") != announcement.get("announcement_id")
            or download.get("security_code") != announcement.get("security_code")):
        raise ValueError("PDF extraction report does not match announcement identity")
    if download.get("source_url") != announcement.get("document_url"):
        raise ValueError("PDF extraction source URL does not match announcement metadata")
    final_url = urlparse(str(download.get("final_url", "")))
    if final_url.scheme != "https" or final_url.hostname != _ALLOWED_HOST:
        raise ValueError("PDF extraction report final URL is outside the CNINFO static host")
    pdf_file = Path(str(download.get("path", ""))).resolve()
    declared_pdf_size = download.get("size_bytes")
    if (isinstance(declared_pdf_size, bool) or not isinstance(declared_pdf_size, int)
            or not 1 <= declared_pdf_size <= DEFAULT_MAX_PDF_BYTES):
        raise ValueError("CNINFO PDF declared size is outside the configured bound")
    if not pdf_file.is_file() or pdf_file.stat().st_size != declared_pdf_size:
        raise ValueError("original CNINFO PDF is missing or has an unexpected size")
    pdf_bytes = pdf_file.read_bytes()
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    if (not pdf_bytes.startswith(b"%PDF-") or pdf_sha != download.get("sha256")
            or len(pdf_bytes) != declared_pdf_size):
        raise ValueError("original CNINFO PDF hash/size does not match extraction report")
    if Path(str(extraction.get("text_path", ""))).resolve() != text_file:
        raise ValueError("text file path does not match extraction report")
    if not text_file.is_file():
        raise FileNotFoundError("extracted CNINFO text is missing")
    declared_text_size = extraction.get("text_size_bytes")
    if (isinstance(declared_text_size, bool) or not isinstance(declared_text_size, int)
            or not 0 <= declared_text_size <= DEFAULT_MAX_TEXT_CHARS * 4):
        raise ValueError("CNINFO extracted text size is outside the configured bound")
    if text_file.stat().st_size != declared_text_size:
        raise ValueError("extracted text size does not match extraction report")
    text_bytes = text_file.read_bytes()
    text = text_bytes.decode("utf-8")
    text_sha = hashlib.sha256(text_bytes).hexdigest()
    declared_text_chars = extraction.get("text_chars")
    if (isinstance(declared_text_chars, bool) or not isinstance(declared_text_chars, int)
            or not 0 <= declared_text_chars <= DEFAULT_MAX_TEXT_CHARS):
        raise ValueError("CNINFO extracted text character count is outside the configured bound")
    if (text_sha != extraction.get("text_sha256")
            or len(text_bytes) != declared_text_size
            or len(text) != declared_text_chars):
        raise ValueError("extracted text hash/size does not match extraction report")
    if extraction.get("status") not in {"extracted", "ocr_required"}:
        raise ValueError("extraction report status is invalid")
    if not isinstance(extraction.get("truncated"), bool):
        raise ValueError("extraction report truncated flag is invalid")
    enriched = dict(announcement)
    enriched.update(
        document_sha256=pdf_sha, document_text_sha256=text_sha,
        document_text_status=extraction["status"],
        document_text_truncated=extraction["truncated"],
    )
    return enriched, text, report
