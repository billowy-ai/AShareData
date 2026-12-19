import hashlib
import json
from pathlib import Path

import pytest

from ashare_data.collection.cninfo_documents import (
    download_cninfo_announcement_pdf, extract_cninfo_pdf_text,
    verify_cninfo_extraction_package, write_cninfo_extraction_report,
)


class FakeResponse:
    def __init__(self, data, *, url="https://static.cninfo.com.cn/finalpage/test.pdf",
                 content_type="application/pdf", content_length=None, chunk_size=7):
        self.data = data
        self.url = url
        self.headers = {"Content-Type": content_type}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        self.chunk_size = chunk_size
        self.offset = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        if self.offset >= len(self.data):
            return b""
        count = min(self.chunk_size, size if size >= 0 else len(self.data))
        chunk = self.data[self.offset:self.offset + count]
        self.offset += len(chunk)
        return chunk


def test_cninfo_pdf_download_is_single_request_bounded_and_hashes_output(tmp_path):
    payload = b"%PDF-1.4\n" + b"x" * 100
    calls = []

    def opener(request, timeout):
        calls.append((request.full_url, timeout))
        return FakeResponse(payload, content_length=len(payload))

    target = tmp_path / "pdf" / "announcement.pdf"
    result = download_cninfo_announcement_pdf(
        "https://static.cninfo.com.cn/finalpage/test.pdf",
        target, max_bytes=1024, opener=opener,
    )
    assert target.read_bytes() == payload
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert result["size_bytes"] == len(payload)
    assert result["request_count"] == 1
    assert len(calls) == 1
    assert calls[0][0] == "https://static.cninfo.com.cn/finalpage/test.pdf"


def test_cninfo_pdf_download_rejects_non_cninfo_url_redirect_and_content_type(tmp_path):
    def forbidden(*args):
        raise AssertionError("network must not be called")

    with pytest.raises(ValueError, match="static.cninfo.com.cn"):
        download_cninfo_announcement_pdf("https://example.com/file.pdf", tmp_path / "bad.pdf",
                                         opener=forbidden)

    redirect = lambda request, timeout: FakeResponse(
        b"%PDF-1.4", url="https://evil.example/file.pdf"
    )
    with pytest.raises(ValueError, match="static.cninfo.com.cn"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "redirect.pdf", opener=redirect
        )

    wrong_type = lambda request, timeout: FakeResponse(b"%PDF-1.4", content_type="text/html")
    with pytest.raises(ValueError, match="content type"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "html.pdf", opener=wrong_type
        )
    assert not (tmp_path / "redirect.pdf").exists()
    assert not (tmp_path / "html.pdf").exists()


def test_cninfo_pdf_download_rejects_declared_and_streamed_size_over_limit(tmp_path):
    payload = b"%PDF-1.4\n" + b"x" * 100
    declared = lambda request, timeout: FakeResponse(payload, content_length=200)
    with pytest.raises(ValueError, match="max_bytes"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "declared.pdf",
            max_bytes=100, opener=declared,
        )
    streamed = lambda request, timeout: FakeResponse(payload, chunk_size=17)
    with pytest.raises(ValueError, match="max_bytes"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "streamed.pdf",
            max_bytes=50, opener=streamed,
        )
    assert not (tmp_path / "streamed.pdf").exists()


def test_cninfo_pdf_download_rejects_non_pdf_payload(tmp_path):
    response = lambda request, timeout: FakeResponse(b"<html>not a PDF</html>")
    with pytest.raises(ValueError, match="not a PDF"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "not-pdf.pdf", opener=response
        )


def test_cninfo_pdf_text_extraction_is_bounded_and_flags_ocr_required(tmp_path):
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class Reader:
        def __init__(self, path):
            self.pages = [Page("风险提示公告正文 " * 10), Page("第二页文本 " * 10)]

    result = extract_cninfo_pdf_text(pdf, max_pages=1, max_text_chars=500,
                                     reader_factory=Reader)
    assert result["page_count"] == 2
    assert result["pages_extracted"] == 1
    assert result["status"] == "extracted"
    assert result["truncated"] is True
    assert "风险提示公告正文" in result["text"]

    class ScannedReader:
        def __init__(self, path):
            self.pages = [Page("")]

    scanned = extract_cninfo_pdf_text(pdf, reader_factory=ScannedReader)
    assert scanned["status"] == "ocr_required"
    assert scanned["text"] == ""


def test_cninfo_pdf_extraction_report_excludes_full_text_but_keeps_hash_metadata(tmp_path):
    download = {"source_url": "https://static.cninfo.com.cn/a.pdf", "sha256": "a" * 64,
                "size_bytes": 123, "text": "should not be serialized"}
    extraction = {"status": "extracted", "text": "full extracted text",
                  "text_sha256": "b" * 64, "text_size_bytes": 20}
    target = write_cninfo_extraction_report(download, extraction, tmp_path / "report.json")
    report = json.loads(target.read_text(encoding="utf-8"))
    encoded = target.read_text(encoding="utf-8")
    assert report["download"]["sha256"] == "a" * 64
    assert report["extraction"]["text_sha256"] == "b" * 64
    assert "full extracted text" not in encoded
    assert "should not be serialized" not in encoded


def test_cninfo_pdf_download_and_extraction_limits_are_validated(tmp_path):
    with pytest.raises(ValueError, match="max_bytes"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "bad.pdf", max_bytes=0,
            opener=lambda *args: pytest.fail("must not call opener"),
        )
    with pytest.raises(ValueError, match="at most 60 seconds"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "timeout.pdf", timeout=61,
            opener=lambda *args: pytest.fail("must not call opener"),
        )
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError, match="max_pages"):
        extract_cninfo_pdf_text(pdf, max_pages=101, reader_factory=lambda path: None)



def test_cninfo_pdf_download_refuses_overwrite_and_content_length_mismatch(tmp_path):
    target = tmp_path / "existing.pdf"
    target.write_bytes(b"previous")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", target,
            opener=lambda *args: pytest.fail("must not make a request"),
        )

    mismatch = lambda request, timeout: FakeResponse(
        b"%PDF-1.4", content_length=100,
    )
    with pytest.raises(ValueError, match="Content-Length"):
        download_cninfo_announcement_pdf(
            "https://static.cninfo.com.cn/file.pdf", tmp_path / "mismatch.pdf",
            max_bytes=1024, opener=mismatch,
        )
    assert not (tmp_path / "mismatch.pdf").exists()



def test_cninfo_pdf_text_extraction_enforces_character_cap_and_report_is_immutable(tmp_path):
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    class Page:
        def extract_text(self):
            return "公告正文内容" * 100

    class Reader:
        def __init__(self, path):
            self.pages = [Page(), Page()]

    extracted = extract_cninfo_pdf_text(
        pdf, max_pages=2, max_text_chars=50, reader_factory=Reader,
    )
    assert extracted["text_chars"] == 50
    assert extracted["pages_extracted"] == 1
    assert extracted["truncated"] is True

    report_path = write_cninfo_extraction_report({}, extracted, tmp_path / "report.json")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        write_cninfo_extraction_report({}, extracted, report_path)



def _write_valid_extraction_package(tmp_path):
    pdf_path = tmp_path / "announcement.pdf"
    pdf_bytes = b"%PDF-1.4\\noriginal-pdf"
    pdf_path.write_bytes(pdf_bytes)
    text_path = tmp_path / "announcement.txt"
    text_bytes = "公司股票自2026年12月19日起实施风险警示。".encode("utf-8")
    text_path.write_bytes(text_bytes)
    download = {
        "announcement_id": "ann-001", "security_code": "600000.SH",
        "source_url": "https://static.cninfo.com.cn/finalpage/ann-001.pdf",
        "final_url": "https://static.cninfo.com.cn/finalpage/ann-001.pdf",
        "path": str(pdf_path.resolve()), "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "size_bytes": len(pdf_bytes), "content_type": "application/pdf", "request_count": 1,
    }
    extraction = {
        "text_path": str(text_path.resolve()),
        "text_sha256": hashlib.sha256(text_bytes).hexdigest(),
        "text_size_bytes": len(text_bytes), "text_chars": len(text_bytes.decode("utf-8")),
        "status": "extracted", "truncated": False,
    }
    report_path = write_cninfo_extraction_report(download, extraction, tmp_path / "report.json")
    announcement = {
        "announcement_id": "ann-001", "security_code": "600000.SH",
        "document_url": download["source_url"],
    }
    return announcement, text_path, report_path, pdf_path


def test_verify_cninfo_extraction_package_binds_pdf_text_and_announcement_identity(tmp_path):
    announcement, text_path, report_path, pdf_path = _write_valid_extraction_package(tmp_path)
    enriched, text, report = verify_cninfo_extraction_package(announcement, text_path, report_path)
    assert enriched["document_sha256"] == hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    assert enriched["document_text_sha256"] == hashlib.sha256(text_path.read_bytes()).hexdigest()
    assert enriched["document_text_status"] == "extracted"
    assert enriched["document_text_truncated"] is False
    assert "实施风险警示" in text
    assert report["download"]["announcement_id"] == "ann-001"


def test_verify_cninfo_extraction_package_rejects_identity_and_artifact_tampering(tmp_path):
    announcement, text_path, report_path, _pdf_path = _write_valid_extraction_package(tmp_path)
    wrong_identity = {**announcement, "announcement_id": "another-announcement"}
    with pytest.raises(ValueError, match="announcement identity"):
        verify_cninfo_extraction_package(wrong_identity, text_path, report_path)

    text_path.write_text("tampered text", encoding="utf-8")
    with pytest.raises(ValueError, match="text size|text hash/size"):
        verify_cninfo_extraction_package(announcement, text_path, report_path)

    pdf_tamper_dir = tmp_path / "pdf-tamper"
    pdf_tamper_dir.mkdir()
    announcement, text_path, report_path, pdf_path = _write_valid_extraction_package(pdf_tamper_dir)
    pdf_path.write_bytes(b"%PDF-1.4 altered")
    with pytest.raises(ValueError, match="PDF hash/size|unexpected size"):
        verify_cninfo_extraction_package(announcement, text_path, report_path)
