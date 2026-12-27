"""Bounded CNINFO announcement discovery for security-risk event research.

This module collects announcement metadata only. It deliberately does not infer
ST/*ST state or business effective dates from announcement titles.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from hashlib import sha256
from typing import Any, Callable, Mapping
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from ..security_master import security_code
from .protocol import BaseCollector

CNINFO_CATEGORIES = {
    "风险提示": "category_fxts_szsh",
    "特别处理和退市": "category_tbclts_szsh",
    "退市整理期": "category_tszlq_szsh",
}
CNINFO_STOCK_LIST_URL = "https://www.cninfo.com.cn/new/data/szse_stock.json"
CNINFO_ANNOUNCEMENT_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_DETAIL_URL = "https://www.cninfo.com.cn/new/disclosure/detail"
CNINFO_DOCUMENT_BASE_URL = "https://static.cninfo.com.cn/"
MAX_CNINFO_STOCK_MAP_BYTES = 10 * 1024 * 1024
MAX_CNINFO_ANNOUNCEMENT_PAGE_BYTES = 2 * 1024 * 1024
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AShareData/1.0)",
    "Referer": "https://www.cninfo.com.cn/",
    "Accept": "application/json, text/plain, */*",
}


def _get_json(url: str, params: Mapping[str, str], timeout: float) -> dict[str, Any]:
    request_url = f"{url}?{urlencode(params)}"
    request = Request(request_url, headers=_HEADERS, method="GET")
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_CNINFO_STOCK_MAP_BYTES + 1)
    if len(raw) > MAX_CNINFO_STOCK_MAP_BYTES:
        raise ValueError("CNINFO stock mapping response exceeds 10 MiB")
    return json.loads(raw.decode("utf-8"))


def _post_json(url: str, data: Mapping[str, str], timeout: float) -> dict[str, Any]:
    payload = urlencode(data).encode("utf-8")
    request = Request(url, data=payload, headers={
        **_HEADERS, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }, method="POST")
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_CNINFO_ANNOUNCEMENT_PAGE_BYTES + 1)
    if len(raw) > MAX_CNINFO_ANNOUNCEMENT_PAGE_BYTES:
        raise ValueError("CNINFO announcement page exceeds 2 MiB")
    return json.loads(raw.decode("utf-8"))


def _validate_scope(
    security: str, start_date: date, end_date: date, category: str, max_rows: int,
) -> str:
    if not isinstance(security, str) or "." not in security:
        raise ValueError("exactly one canonical security code is required")
    base, exchange = security.strip().upper().rsplit(".", 1)
    canonical = security_code(base, exchange)
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid inclusive start_date/end_date are required")
    if (end_date - start_date).days > 6:
        raise ValueError("CNINFO announcement query is limited to 7 calendar days")
    if category not in CNINFO_CATEGORIES:
        raise ValueError(f"unsupported CNINFO risk-event category: {category}")
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 30:
        raise ValueError("max_rows must be between 1 and 30")
    return canonical


def fetch_cninfo_event_announcements(
    security: str,
    start_date: date,
    end_date: date,
    *,
    category: str = "风险提示",
    max_rows: int = 30,
    timeout: float = 15.0,
    get_json: Callable[[str, Mapping[str, str], float], dict[str, Any]] | None = None,
    post_json: Callable[[str, Mapping[str, str], float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch one security/category/date window, requesting exactly one page.

    Two HTTP requests are made: the CNINFO code-to-orgId mapping and one
    announcement page. Pagination and automatic retries are intentionally disabled.
    """
    canonical = _validate_scope(security, start_date, end_date, category, max_rows)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 60:
        raise ValueError("timeout must be greater than 0 and at most 60 seconds")
    base, _exchange = canonical.rsplit(".", 1)
    get_json = get_json or _get_json
    post_json = post_json or _post_json

    stock_payload = get_json(CNINFO_STOCK_LIST_URL, {}, float(timeout))
    stock_list = stock_payload.get("stockList") if isinstance(stock_payload, dict) else None
    if not isinstance(stock_list, list):
        raise ValueError("CNINFO stock mapping response has no stockList")
    matches = [item for item in stock_list if isinstance(item, dict) and str(item.get("code", "")).strip() == base]
    if len(matches) != 1 or not str(matches[0].get("orgId", "")).strip():
        raise ValueError(f"CNINFO stock mapping does not uniquely identify {canonical}")
    org_id = str(matches[0]["orgId"]).strip()

    payload = {
        "pageNum": "1", "pageSize": str(max_rows), "column": "szse",
        "tabName": "fulltext", "plate": "", "stock": f"{base},{org_id}",
        "searchkey": "", "secid": "", "category": CNINFO_CATEGORIES[category],
        "trade": "", "seDate": f"{start_date.isoformat()}~{end_date.isoformat()}",
        "sortName": "", "sortType": "", "isHLtitle": "true",
    }
    response = post_json(CNINFO_ANNOUNCEMENT_URL, payload, float(timeout))
    if not isinstance(response, dict):
        raise ValueError("CNINFO announcement response must be an object")
    try:
        total_count = int(response.get("totalAnnouncement", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("CNINFO totalAnnouncement is invalid") from exc
    rows = response.get("announcements")
    # CNINFO returns null for announcements when the reported total is zero.
    if "totalAnnouncement" in response and "announcements" in response and rows is None and total_count == 0:
        rows = []
    if total_count < 0 or not isinstance(rows, list):
        raise ValueError("CNINFO announcement response has invalid count or announcements")
    if len(rows) > max_rows:
        raise ValueError(f"CNINFO returned more than max_rows={max_rows}")
    if total_count < len(rows):
        raise ValueError("CNINFO totalAnnouncement is smaller than returned row count")
    if total_count > 0 and not rows:
        raise ValueError("CNINFO reported announcements but returned an empty first page")
    return {
        "security_code": canonical, "category": category,
        "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
        "total_count": total_count, "returned_count": len(rows),
        "truncated": total_count > len(rows), "max_rows": max_rows,
        "request_count": 2, "rows": rows,
    }


def normalize_cninfo_event_announcements(
    result: Mapping[str, Any],
    *,
    collected_at: datetime,
    max_rows: int = 30,
) -> list[dict[str, Any]]:
    """Normalize CNINFO announcement metadata without inferring event semantics."""
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    rows = result.get("rows")
    if (isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 30):
        raise ValueError("max_rows must be between 1 and 30")
    if not isinstance(rows, list) or len(rows) > max_rows:
        raise ValueError("CNINFO result rows are missing or exceed max_rows")
    security = result.get("security_code")
    if not isinstance(security, str) or "." not in security:
        raise ValueError("CNINFO result requires one canonical security_code")
    base, exchange = security.rsplit(".", 1)
    canonical = security_code(base, exchange)
    category = result.get("category")
    if category not in CNINFO_CATEGORIES:
        raise ValueError("unsupported CNINFO result category")
    start = date.fromisoformat(str(result.get("start_date")))
    end = date.fromisoformat(str(result.get("end_date")))
    if start > end or (end - start).days > 6:
        raise ValueError("CNINFO result date scope is invalid")
    total_count = result.get("total_count")
    if isinstance(total_count, bool) or not isinstance(total_count, int) or total_count < len(rows):
        raise ValueError("CNINFO total_count is invalid")
    returned_count = result.get("returned_count", len(rows))
    if isinstance(returned_count, bool) or not isinstance(returned_count, int) or returned_count != len(rows):
        raise ValueError("CNINFO returned_count does not match rows")
    truncated = result.get("truncated")
    if not isinstance(truncated, bool) or truncated != (total_count > len(rows)):
        raise ValueError("CNINFO truncation flag does not match counts")

    collected = collected_at.astimezone(timezone.utc)
    local_tz = ZoneInfo("Asia/Shanghai")
    normalized, seen = [], set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping):
            raise TypeError(f"CNINFO announcement row {index} must be a mapping")
        raw_code = str(raw.get("secCode", "")).strip()
        if raw_code != base:
            raise ValueError(f"CNINFO row {index} does not match requested security")
        record_id = str(raw.get("announcementId", "")).strip()
        title = str(raw.get("announcementTitle", "")).strip()
        if not record_id or not title:
            raise ValueError(f"CNINFO row {index} requires announcementId and announcementTitle")
        try:
            timestamp_ms = int(raw.get("announcementTime"))
            announced_at = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise ValueError(f"CNINFO row {index} has invalid announcementTime") from exc
        announcement_date = announced_at.astimezone(local_tz).date()
        if not start <= announcement_date <= end:
            raise ValueError(f"CNINFO row {index} announcement date is outside requested range")
        org_id = str(raw.get("orgId", "")).strip()
        if not org_id:
            raise ValueError(f"CNINFO row {index} is missing orgId")
        identity = f"cninfo|{canonical}|{record_id}|{category}"
        announcement_id = sha256(identity.encode("utf-8")).hexdigest()
        if announcement_id in seen:
            raise ValueError("duplicate CNINFO announcement in bounded result")
        seen.add(announcement_id)
        detail_url = CNINFO_DETAIL_URL + "?" + urlencode({
            "stockCode": base, "announcementId": record_id, "orgId": org_id,
            "announcementTime": announced_at.astimezone(local_tz).strftime("%Y-%m-%d %H:%M:%S"),
        })
        adjunct = str(raw.get("adjunctUrl", "") or "").strip()
        if adjunct.startswith("http://static.cninfo.com.cn/"):
            adjunct = "https://" + adjunct[len("http://"):]
        document_url = (adjunct if adjunct.startswith(("https://", "http://")) else
                        CNINFO_DOCUMENT_BASE_URL + adjunct.lstrip("/") if adjunct else None)
        normalized.append({
            "announcement_id": announcement_id, "security_code": canonical,
            "announcement_title": title, "announcement_date": announcement_date,
            "announced_at": announced_at, "query_category": category,
            "source": "cninfo", "source_record_id": record_id, "source_org_id": org_id,
            "source_url": detail_url, "document_url": document_url,
            "query_start_date": start, "query_end_date": end, "collected_at": collected,
        })
    return sorted(normalized, key=lambda row: (row["announced_at"], row["announcement_id"]))



class CNInfoEventAnnouncementCollector(BaseCollector):
    """CollectionEngine adapter for one-security CNINFO announcement queries."""

    source_id = "cninfo"
    dataset_name = "security_event_announcements"

    def __init__(self, fetcher: Callable[..., dict[str, Any]] = fetch_cninfo_event_announcements):
        self.fetcher = fetcher
        self.last_result_metadata: dict[str, Any] = {}

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match CNINFO event-announcement collector")
        if len(request.security_codes) != 1 or request.start_date is None or request.end_date is None:
            raise ValueError("CNINFO announcement collection requires one security and explicit date bounds")
        self.last_result_metadata = {}
        category = request.parameters.get("category", "风险提示")
        max_rows = request.parameters.get("max_rows", 30)
        result = self.fetcher(
            request.security_codes[0], request.start_date, request.end_date,
            category=category, max_rows=max_rows,
        )
        self.last_result_metadata = {
            key: result[key] for key in (
                "security_code", "category", "start_date", "end_date", "total_count",
                "returned_count", "truncated", "max_rows", "request_count",
            )
        }
        for row in result["rows"]:
            yield {
                **row, "security_code": request.security_codes[0],
                "_query_total_count": result["total_count"],
                "_query_truncated": result["truncated"],
                "_query_category": category,
                "_query_start_date": result["start_date"],
                "_query_end_date": result["end_date"],
            }
