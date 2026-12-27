"""TongDaXin public index F10 adapter. Preserve provider dates and flags."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .index_constituents import _index_code, _security_code
from .protocol import BaseCollector

_BASE = "http://page1.tdx.com.cn:7615/TQLEX"
_ORIGIN = "http://page1.tdx.com.cn:7615"
_PAGE = _ORIGIN + "/site/sketchf10/zsf10/html/skef10_zs_ag_jbxx.html"
_MEMBERS = "CWServ.skef10_zs_cfgsj_cfgjcsj"
_VALUATION = "CWServ.skef10_zs_jbxx_gzxx"


class TdxF10Client:
    """Rate-limited client. An incomplete page sequence is always an error."""

    def __init__(self, *, timeout=20, attempts=3):
        if timeout <= 0 or attempts < 1:
            raise ValueError("timeout and attempts must be positive")
        self.timeout, self.attempts = timeout, attempts
        self._last_call = 0.0

    def post(self, entry, params):
        body = json.dumps({"Params": params}, ensure_ascii=False).encode("utf-8")
        req = Request(_BASE + "?" + urlencode({"Entry": entry}), data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": _ORIGIN, "Referer": _PAGE,
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": "Mozilla/5.0",
        })
        for attempt in range(self.attempts):
            delay = 1 / 1.2 - (time.monotonic() - self._last_call)
            if delay > 0:
                time.sleep(delay)
            self._last_call = time.monotonic()
            try:
                with urlopen(req, timeout=self.timeout) as response:
                    data = json.load(response)
                break
            except (HTTPError, URLError, TimeoutError, OSError) as exc:
                if isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                    raise
                if attempt + 1 == self.attempts:
                    raise RuntimeError(f"TDX F10 request failed: {entry}") from exc
                time.sleep((5 if isinstance(exc, HTTPError) and exc.code in (429, 503) else 2) * (attempt + 1))
        if not isinstance(data, dict) or data.get("ErrorCode") != 0:
            raise RuntimeError(f"TDX F10 business error: {entry}: {str(data)[:200]}")
        return data

    def members(self, index_code, kind, *, page_size=50, max_pages=1000):
        base = _index_code(index_code).split(".")[0]
        if kind not in ("001", "002") or not 1 <= page_size <= 100 or max_pages < 1:
            raise ValueError("invalid member query options")
        rows, seen, total = [], set(), None
        for page in range(1, max_pages + 1):
            sets = self.post(_MEMBERS, [kind, base, page, page_size]).get("ResultSets", [])
            if not sets or not isinstance(sets[0].get("Content"), list):
                raise RuntimeError("TDX F10 missing member result")
            totals = [s["Content"][0][0] for s in sets[1:]
                      if s.get("ColName") == ["zs"] and s.get("Content") and s["Content"][0]]
            # The gateway reports zs on page one and may omit it on later pages.
            if len(totals) > 1 or (not totals and total is None):
                raise RuntimeError("TDX F10 missing or ambiguous member total")
            count = int(totals[0]) if totals else total
            if count < 0 or (total is not None and count != total):
                raise RuntimeError("TDX F10 member total changed during pagination")
            total = count
            chunk = sets[0]["Content"]
            for row in chunk:
                if not isinstance(row, list) or len(row) < (4 if kind == "001" else 5):
                    raise RuntimeError("TDX F10 malformed member row")
                key = tuple(str(v) for v in row)
                if key in seen:
                    raise RuntimeError("TDX F10 duplicate member row or repeated page")
                seen.add(key)
                rows.append(row)
            if len(rows) == total:
                return rows
            if not chunk or len(rows) > total:
                raise RuntimeError("TDX F10 incomplete or inconsistent member pagination")
        raise RuntimeError("TDX F10 member pagination exceeded max_pages")

    def valuation(self, index_code, kind, period="all"):
        base = _index_code(index_code).split(".")[0]
        if kind not in ("003", "004") or period not in ("1y", "3y", "5y", "10y", "all"):
            raise ValueError("invalid valuation query options")
        sets = self.post(_VALUATION, [kind, base, "" if period == "all" else period, ""]).get("ResultSets")
        if not sets or not isinstance(sets[0].get("Content"), list):
            raise RuntimeError("TDX F10 missing valuation result")
        return sets[0]["Content"]


def fetch_tdx_f10_current(index_code, snapshot_date, *, client=None):
    """Current list only. The provider's date is a reported reference date."""
    if snapshot_date != datetime.now(ZoneInfo("Asia/Shanghai")).date():
        raise ValueError("TDX F10 current members cannot backfill historical snapshots")
    rows = (client or TdxF10Client()).members(index_code, "001")
    return [{"code": r[0], "name": r[1], "reference_date": r[2], "flag": r[3]} for r in rows]


class TdxF10AdjustmentCollector(BaseCollector):
    source_id = "tdx_f10"
    dataset_name = "index_constituent_adjustments"

    def __init__(self, client=None):
        self.client = client or TdxF10Client()

    def collect(self, request):
        if (request.source_id, request.dataset_name) != (self.source_id, self.dataset_name):
            raise ValueError("request does not match TDX F10 adjustment collector")
        if not request.security_codes or request.start_date or request.end_date:
            raise ValueError("adjustments require index codes and no date bounds")
        for code in request.security_codes:
            rows = self.client.members(code, "002")
            if not rows:
                raise ValueError(f"empty TDX F10 adjustments for {code}")
            for row in rows:
                yield {"index_code": _index_code(code), "row": row}


def normalize_tdx_f10_adjustments(records, *, collected_at=None):
    """Keep reported dates and flag; no PIT availability or interval inference."""
    stamp = collected_at or datetime.now(timezone.utc)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    output, seen = [], set()
    for record in records:
        index = _index_code(record["index_code"])
        row = record["row"]
        if len(row) < 5:
            raise ValueError("malformed adjustment row")
        member = _security_code(row[0])
        start = date.fromisoformat(str(row[2])[:10])
        end = date.fromisoformat(str(row[3])[:10]) if row[3] not in (None, "") else None
        if end is not None and end < start:
            raise ValueError("reported out date precedes reported in date")
        identity = json.dumps([index, member, str(start), str(end) if end else None, str(row[4])],
                              ensure_ascii=False, separators=(",", ":"))
        record_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        if record_id in seen:
            raise ValueError("duplicate TDX F10 adjustment")
        seen.add(record_id)
        output.append({"index_code": index, "member_code": member,
                       "security_name": str(row[1]) if row[1] is not None else None,
                       "reported_in_date": start, "reported_out_date": end,
                       "provider_flag": str(row[4]) if row[4] is not None else None,
                       "source_record_id": record_id, "source": "tdx_f10", "collected_at": stamp})
    if not output:
        raise ValueError("empty TDX F10 adjustment records")
    return output


def _number(value):
    if value in (None, "", "-", "--"):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"invalid valuation: {value!r}") from exc
    if not number.is_finite():
        raise ValueError(f"non-finite valuation: {value!r}")
    return number


class TdxF10ValuationCollector(BaseCollector):
    source_id = "tdx_f10"
    dataset_name = "index_valuation_daily"

    def __init__(self, client=None):
        self.client = client or TdxF10Client()

    def collect(self, request):
        if (request.source_id, request.dataset_name) != (self.source_id, self.dataset_name):
            raise ValueError("request does not match TDX F10 valuation collector")
        if not request.security_codes or not request.start_date or not request.end_date:
            raise ValueError("valuation requires index codes and date bounds")
        period = request.parameters.get("period", "all")
        for code in request.security_codes:
            index = _index_code(code)
            found = False
            for kind in ("003", "004"):
                for row in self.client.valuation(index, kind, period):
                    day = date.fromisoformat(str(row[2 if kind == "003" else 0])[:10])
                    if request.start_date <= day <= request.end_date:
                        found = True
                        yield {"index_code": index, "kind": kind, "row": row}
            if not found:
                raise ValueError(f"no TDX F10 valuation in requested range for {code}")


def normalize_tdx_f10_valuation(records, *, collected_at=None):
    stamp = collected_at or datetime.now(timezone.utc)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("collected_at must be timezone aware")
    grouped, seen = {}, set()
    for item in records:
        index, kind, row = _index_code(item["index_code"]), item["kind"], item["row"]
        if kind not in ("003", "004"):
            raise ValueError("unknown valuation kind")
        day = date.fromisoformat(str(row[2 if kind == "003" else 0])[:10])
        entry = grouped.setdefault((index, day), {"index_code": index, "trade_date": day,
            "pe": None, "pcf": None, "pe_ttm": None, "source": "tdx_f10", "collected_at": stamp})
        marker = (index, day, kind)
        if marker in seen:
            raise ValueError("duplicate valuation observation")
        seen.add(marker)
        if kind == "003":
            entry.update(pe=_number(row[3]), pcf=_number(row[4]))
        else:
            entry["pe_ttm"] = _number(row[1])
    if not grouped:
        raise ValueError("empty TDX F10 valuation records")
    return [grouped[key] for key in sorted(grouped)]
