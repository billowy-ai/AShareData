from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from ashare_data.collection.security_events import (
    CNINFO_ANNOUNCEMENT_URL, CNINFO_STOCK_LIST_URL, CNInfoEventAnnouncementCollector,
    fetch_cninfo_event_announcements, normalize_cninfo_event_announcements,
)


def _raw(announcement_id="ann-1", *, code="600000", title="关于股票被实施其他风险警示的公告"):
    announced = datetime(2026, 12, 18, 8, 30, tzinfo=timezone.utc)
    return {
        "secCode": code, "secName": "浦发银行", "announcementId": announcement_id,
        "orgId": "gssh0600000", "announcementTitle": title,
        "announcementTime": int(announced.timestamp() * 1000),
        "adjunctUrl": "finalpage/2026-12-18/ann-1.PDF",
    }


def test_cninfo_fetch_is_one_security_one_category_one_page_and_marks_truncation():
    calls = []

    def get_json(url, params, timeout):
        calls.append(("GET", url, dict(params), timeout))
        assert url == CNINFO_STOCK_LIST_URL
        return {"stockList": [{"code": "600000", "orgId": "gssh0600000"}]}

    def post_json(url, data, timeout):
        calls.append(("POST", url, dict(data), timeout))
        assert url == CNINFO_ANNOUNCEMENT_URL
        return {"totalAnnouncement": "45", "announcements": [_raw("ann-1"), _raw("ann-2")]}

    result = fetch_cninfo_event_announcements(
        "600000.SH", date(2026, 12, 15), date(2026, 12, 19),
        category="特别处理和退市", max_rows=2, get_json=get_json, post_json=post_json,
    )
    assert result["security_code"] == "600000.SH"
    assert result["request_count"] == 2
    assert result["total_count"] == 45
    assert result["returned_count"] == 2
    assert result["truncated"] is True
    assert len(calls) == 2
    assert calls[1][2]["pageNum"] == "1"
    assert calls[1][2]["pageSize"] == "2"
    assert calls[1][2]["stock"] == "600000,gssh0600000"
    assert calls[1][2]["category"] == "category_tbclts_szsh"
    assert calls[1][2]["seDate"] == "2026-12-15~2026-12-19"


def test_cninfo_fetch_rejects_positive_total_with_empty_first_page():
    def get_json(url, params, timeout):
        return {"stockList": [{"code": "600000", "orgId": "gssh0600000"}]}

    def post_json(url, data, timeout):
        return {"totalAnnouncement": "12", "announcements": []}

    with pytest.raises(ValueError, match="empty first page"):
        fetch_cninfo_event_announcements(
            "600000.SH", date(2026, 12, 18), date(2026, 12, 18),
            get_json=get_json, post_json=post_json,
        )


def test_cninfo_fetch_rejects_unbounded_or_invalid_requests_before_network():
    def forbidden(*args):
        raise AssertionError("network transport must not be called")

    with pytest.raises(ValueError, match="7 calendar days"):
        fetch_cninfo_event_announcements(
            "600000.SH", date(2026, 12, 1), date(2026, 12, 8),
            get_json=forbidden, post_json=forbidden,
        )
    with pytest.raises(ValueError, match="max_rows"):
        fetch_cninfo_event_announcements(
            "600000.SH", date(2026, 12, 18), date(2026, 12, 18),
            max_rows=31, get_json=forbidden, post_json=forbidden,
        )
    with pytest.raises(ValueError, match="unsupported CNINFO"):
        fetch_cninfo_event_announcements(
            "600000.SH", date(2026, 12, 18), date(2026, 12, 18),
            category="全部", get_json=forbidden, post_json=forbidden,
        )
    with pytest.raises(ValueError, match="at most 60 seconds"):
        fetch_cninfo_event_announcements(
            "600000.SH", date(2026, 12, 18), date(2026, 12, 18),
            timeout=61, get_json=forbidden, post_json=forbidden,
        )


def test_cninfo_normalization_keeps_announcement_metadata_without_inventing_event_dates():
    result = {
        "security_code": "600000.SH", "category": "风险提示",
        "start_date": "2026-12-18", "end_date": "2026-12-18",
        "total_count": 1, "returned_count": 1, "truncated": False,
        "max_rows": 30, "request_count": 2, "rows": [_raw()],
    }
    rows = normalize_cninfo_event_announcements(
        result, collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    assert len(rows) == 1
    row = rows[0]
    assert row["security_code"] == "600000.SH"
    assert row["announcement_date"] == date(2026, 12, 18)
    assert row["announced_at"] == datetime(2026, 12, 18, 8, 30, tzinfo=timezone.utc)
    assert row["query_category"] == "风险提示"
    assert row["source"] == "cninfo"
    assert row["source_record_id"] == "ann-1"
    assert row["document_url"] == "https://static.cninfo.com.cn/finalpage/2026-12-18/ann-1.PDF"
    detail_query = parse_qs(urlparse(row["source_url"]).query)
    assert detail_query["announcementId"] == ["ann-1"]
    assert "event_type" not in row
    assert "effective_date" not in row
    assert "end_date" not in row


def test_cninfo_normalization_rejects_wrong_security_duplicate_and_out_of_range_rows():
    base = {
        "security_code": "600000.SH", "category": "风险提示",
        "start_date": "2026-12-18", "end_date": "2026-12-18",
        "total_count": 1, "returned_count": 1, "truncated": False,
        "max_rows": 30, "request_count": 2, "rows": [_raw()],
    }
    with pytest.raises(ValueError, match="does not match"):
        normalize_cninfo_event_announcements(
            {**base, "rows": [_raw(code="000001")]},
            collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
    duplicate = {**base, "total_count": 2, "returned_count": 2,
                 "rows": [_raw("same"), _raw("same")]}
    with pytest.raises(ValueError, match="duplicate"):
        normalize_cninfo_event_announcements(
            duplicate, collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
    outside = {**base, "rows": [_raw()]}
    outside["rows"][0]["announcementTime"] = int(
        datetime(2026, 12, 17, 8, 30, tzinfo=timezone.utc).timestamp() * 1000
    )
    with pytest.raises(ValueError, match="outside requested range"):
        normalize_cninfo_event_announcements(
            outside, collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )



def test_cninfo_collector_enforces_single_security_and_carries_bounded_query_metadata():
    from ashare_data.collection.protocol import CollectionRequest

    calls = []

    def fetcher(security, start, end, *, category, max_rows):
        calls.append((security, start, end, category, max_rows))
        return {
            "security_code": security, "category": category,
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "total_count": 3, "returned_count": 1, "truncated": True,
            "max_rows": max_rows, "request_count": 2, "rows": [_raw()],
        }

    collector = CNInfoEventAnnouncementCollector(fetcher)
    request = CollectionRequest(
        source_id="cninfo", dataset_name="security_event_announcements",
        run_id="cninfo-smoke", start_date=date(2026, 12, 18), end_date=date(2026, 12, 18),
        security_codes=("600000.SH",), parameters={"category": "风险提示", "max_rows": 1},
    )
    rows = list(collector.collect(request))
    assert len(rows) == 1
    assert rows[0]["security_code"] == "600000.SH"
    assert rows[0]["_query_total_count"] == 3
    assert rows[0]["_query_truncated"] is True
    assert collector.last_result_metadata["request_count"] == 2
    assert calls == [("600000.SH", date(2026, 12, 18), date(2026, 12, 18), "风险提示", 1)]

    unbounded = CollectionRequest(
        source_id="cninfo", dataset_name="security_event_announcements",
        run_id="cninfo-unbounded", start_date=date(2026, 12, 18), end_date=date(2026, 12, 18),
        security_codes=("600000.SH", "000001.SZ"), parameters={"category": "风险提示", "max_rows": 1},
    )
    with pytest.raises(ValueError, match="one security"):
        list(collector.collect(unbounded))



def test_cninfo_empty_announcement_window_is_valid_and_not_truncated():
    result = {
        "security_code": "600000.SH", "category": "风险提示",
        "start_date": "2026-12-18", "end_date": "2026-12-18",
        "total_count": 0, "returned_count": 0, "truncated": False,
        "max_rows": 30, "request_count": 2, "rows": [],
    }
    assert normalize_cninfo_event_announcements(
        result, collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    ) == []



def test_cninfo_normalizer_upgrades_known_static_pdf_http_links_to_https():
    raw = _raw()
    raw["adjunctUrl"] = "http://static.cninfo.com.cn/finalpage/2026-12-18/ann-1.PDF"
    result = {
        "security_code": "600000.SH", "category": "风险提示",
        "start_date": "2026-12-18", "end_date": "2026-12-18",
        "total_count": 1, "returned_count": 1, "truncated": False,
        "max_rows": 30, "request_count": 2, "rows": [raw],
    }
    rows = normalize_cninfo_event_announcements(
        result, collected_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    assert rows[0]["document_url"].startswith("https://static.cninfo.com.cn/")



def test_security_event_binding_rejects_conflicting_document_evidence_for_same_record_id():
    from ashare_data.security_events_pipeline import bind_security_events_to_announcements

    announcements = [
        {
            "security_code": "600000.SH", "source_record_id": "cninfo-dup",
            "announcement_date": date(2026, 12, 18),
            "announced_at": datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
            "source_url": "https://example.org/notice",
            "document_sha256": "a" * 64,
        },
        {
            "security_code": "600000.SH", "source_record_id": "cninfo-dup",
            "announcement_date": date(2026, 12, 18),
            "announced_at": datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
            "source_url": "https://example.org/notice",
            "document_sha256": "b" * 64,
        },
    ]
    with pytest.raises(ValueError, match="ambiguous"):
        bind_security_events_to_announcements([{
            "security_code": "600000.SH", "source_record_id": "cninfo-dup",
            "event_type": "risk_warning_applied", "event_subtype": "ST",
            "effective_date": date(2026, 12, 21), "revision_id": "r1",
        }], announcements)


def test_cninfo_accepts_null_announcements_only_for_explicit_zero():
    def get_json(*args):
        return {"stockList": [{"code": "600000", "orgId": "gssh0600000"}]}
    def fetch(payload):
        return fetch_cninfo_event_announcements(
            "600000.SH", date(2025, 12, 1), date(2025, 12, 5),
            get_json=get_json, post_json=lambda *args: payload,
        )
    result = fetch({"totalAnnouncement": "0", "announcements": None})
    assert result["rows"] == [] and result["total_count"] == 0
    with pytest.raises(ValueError):
        fetch({"totalAnnouncement": "1", "announcements": None})
    with pytest.raises(ValueError):
        fetch({"totalAnnouncement": "0"})
