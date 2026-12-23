"""Deterministic bounded CNINFO announcement-query planning."""
from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Iterable, Sequence

from .collection.security_events import CNINFO_CATEGORIES
from .security_master import security_code


def plan_cninfo_announcement_queries(
    security_codes: Iterable[str],
    start_date: date,
    end_date: date,
    *,
    categories: Sequence[str] = tuple(CNINFO_CATEGORIES),
    window_days: int = 7,
    max_requests: int = 100_000,
) -> dict:
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid inclusive start_date/end_date are required")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or not 1 <= window_days <= 7:
        raise ValueError("window_days must be between 1 and 7")
    if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 1:
        raise ValueError("max_requests must be positive")
    codes = []
    for raw in security_codes:
        if not isinstance(raw, str) or "." not in raw:
            raise ValueError("every security code must include an exchange suffix")
        base, exchange = raw.strip().upper().rsplit(".", 1)
        codes.append(security_code(base, exchange))
    if not codes or len(set(codes)) != len(codes):
        raise ValueError("security universe must be non-empty and unique")
    selected_categories = tuple(categories)
    if not selected_categories or len(set(selected_categories)) != len(selected_categories):
        raise ValueError("categories must be non-empty and unique")
    unknown = sorted(set(selected_categories) - set(CNINFO_CATEGORIES))
    if unknown:
        raise ValueError(f"unsupported CNINFO categories: {unknown}")

    windows = []
    cursor = start_date
    while cursor <= end_date:
        window_end = min(end_date, cursor + timedelta(days=window_days - 1))
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    request_count = len(codes) * len(selected_categories) * len(windows)
    if request_count > max_requests:
        raise ValueError(
            f"plan requires {request_count} requests, exceeding max_requests={max_requests}"
        )

    requests = []
    for code in codes:
        for category in selected_categories:
            for window_start, window_end in windows:
                identity = "|".join((
                    code, category, window_start.isoformat(), window_end.isoformat(),
                ))
                request_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
                requests.append({
                    "request_id": request_id,
                    "run_id": f"cninfo-event-{request_id}",
                    "security_code": code,
                    "category": category,
                    "start_date": window_start.isoformat(),
                    "end_date": window_end.isoformat(),
                    "max_rows": 30,
                    "page_limit": 1,
                    "truncation_requires_refinement": True,
                })
    return {
        "plan_version": 1,
        "source": "cninfo",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "window_days": window_days,
        "categories": list(selected_categories),
        "security_count": len(codes),
        "window_count": len(windows),
        "request_count": request_count,
        "execution_status": "not_executed",
        "coverage_complete": False,
        "requests": requests,
    }


def validate_cninfo_announcement_plan(plan: dict) -> dict:
    if not isinstance(plan, dict) or plan.get("plan_version") != 1:
        raise ValueError("unsupported CNINFO announcement plan version")
    requests = plan.get("requests")
    if not isinstance(requests, list) or not requests:
        raise ValueError("CNINFO plan requests must be a non-empty list")
    if plan.get("request_count") != len(requests):
        raise ValueError("CNINFO plan request_count mismatch")
    seen = set()
    for item in requests:
        if not isinstance(item, dict):
            raise ValueError("CNINFO plan request must be an object")
        request_id = item.get("request_id")
        if not isinstance(request_id, str) or not request_id or request_id in seen:
            raise ValueError("CNINFO plan contains invalid/duplicate request_id")
        seen.add(request_id)
        start = date.fromisoformat(item["start_date"])
        end = date.fromisoformat(item["end_date"])
        if start > end or (end - start).days > 6:
            raise ValueError("CNINFO plan contains a query window longer than 7 calendar days")
        if item.get("category") not in CNINFO_CATEGORIES:
            raise ValueError("CNINFO plan contains unsupported category")
        if item.get("max_rows") != 30 or item.get("page_limit") != 1:
            raise ValueError("CNINFO plan query limits do not match bounded collector")
        expected = hashlib.sha256("|".join((
            item["security_code"], item["category"], item["start_date"], item["end_date"],
        )).encode("utf-8")).hexdigest()[:20]
        if request_id != expected or item.get("run_id") != f"cninfo-event-{expected}":
            raise ValueError("CNINFO plan request identity mismatch")
    return plan
