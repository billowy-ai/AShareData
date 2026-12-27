"""RAW security lifecycle collectors."""
from __future__ import annotations

from .protocol import BaseCollector
from ..security_master import security_code


class BaoStockLifecycleCollector(BaseCollector):
    """Collect stock basic records, retaining the provider's IPO and out dates."""

    source_id = "baostock"
    dataset_name = "security_lifecycle_source"

    def __init__(self, api=None):
        self.api = api

    def collect(self, request):
        if (request.source_id, request.dataset_name) != (self.source_id, self.dataset_name):
            raise ValueError("request does not match BaoStock lifecycle collector")
        if request.start_date or request.end_date:
            raise ValueError("BaoStock stock basic does not accept date bounds")
        codes = []
        for code in request.security_codes:
            if not isinstance(code, str) or "." not in code:
                raise ValueError("canonical security code required")
            base, exchange = code.strip().upper().rsplit(".", 1)
            canonical = security_code(base, exchange)
            codes.append(f"{exchange.lower()}.{canonical.split('.')[0]}")
        if len(set(codes)) != len(codes):
            raise ValueError("duplicate BaoStock security codes")
        api = self.api
        if api is None:
            import baostock as api
        login = api.login()
        if login.error_code != "0":
            raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
        try:
            seen = set()
            for code in codes or [None]:
                result = api.query_stock_basic(code=code) if code else api.query_stock_basic()
                if result.error_code != "0":
                    raise RuntimeError(f"BaoStock stock basic failed: {result.error_code} {result.error_msg}")
                if not {"code", "type", "ipoDate", "outDate"}.issubset(result.fields):
                    raise ValueError("BaoStock stock basic has missing fields")
                found = 0
                while result.next():
                    row = dict(zip(result.fields, result.get_row_data()))
                    if code and str(row["code"]).lower() != code:
                        raise ValueError("BaoStock returned a different security")
                    if str(row["type"]).strip() != "1":
                        continue
                    identity = str(row["code"]).lower()
                    if identity in seen:
                        raise ValueError(f"duplicate BaoStock stock basic: {identity}")
                    seen.add(identity)
                    found += 1
                    yield row
                if result.error_code != "0":
                    raise RuntimeError(f"BaoStock stock basic iteration failed: {result.error_code} {result.error_msg}")
                if code and found != 1:
                    raise ValueError(f"BaoStock returned no stock basic record for {code}")
            if not seen:
                raise ValueError("BaoStock returned no stock basic records")
        finally:
            api.logout()


class AKShareDelistingCollector(BaseCollector):
    source_id = "akshare"
    dataset_name = "security_lifecycle_source"

    def __init__(self, sh_fetch=None, sz_fetch=None):
        self._sh_fetch = sh_fetch
        self._sz_fetch = sz_fetch

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match AKShare lifecycle collector")
        if request.security_codes:
            raise ValueError("exchange delisting discovery does not accept a partial code list")
        if self._sh_fetch is None or self._sz_fetch is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise RuntimeError("Install AKShare: pip install akshare") from exc
            sh_fetch = self._sh_fetch or ak.stock_info_sh_delist
            sz_fetch = self._sz_fetch or ak.stock_info_sz_delist
        else:
            sh_fetch, sz_fetch = self._sh_fetch, self._sz_fetch

        specs = (
            ("SH", "stock_info_sh_delist", lambda: sh_fetch(symbol="全部")),
            ("SZ", "stock_info_sz_delist", lambda: sz_fetch(symbol="终止上市公司")),
        )
        total = 0
        for exchange, endpoint, fetch in specs:
            frame = fetch()
            if frame is None:
                raise ValueError(f"AKShare {endpoint} returned None")
            if hasattr(frame, "empty") and frame.empty:
                raise ValueError(f"AKShare {endpoint} returned an empty table")
            rows = frame.to_dict(orient="records") if hasattr(frame, "to_dict") else list(frame)
            if not rows:
                raise ValueError(f"AKShare {endpoint} returned no rows")
            for row in rows:
                if not isinstance(row, dict):
                    row = dict(row)
                yield {**row, "_exchange": exchange, "_source_endpoint": endpoint}
                total += 1
        if total == 0:
            raise ValueError("AKShare exchange delisting lists returned no records")
