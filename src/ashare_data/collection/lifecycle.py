"""RAW BaoStock stock-universe collector for lifecycle enrichment."""
from __future__ import annotations

from collections.abc import Mapping

from .protocol import BaseCollector


class BaoStockLifecycleCollector(BaseCollector):
    source_id = "baostock"
    dataset_name = "security_lifecycle_source"

    def __init__(self, login=None, query_stock_basic=None, logout=None):
        self._login = login
        self._query = query_stock_basic
        self._logout = logout

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match BaoStock lifecycle collector")
        if request.security_codes:
            raise ValueError("full BaoStock lifecycle discovery does not accept a partial code list")

        if self._login is None or self._query is None or self._logout is None:
            try:
                import baostock as bs
            except ImportError as exc:
                raise RuntimeError("Install BaoStock: pip install baostock") from exc
            login, query, logout = bs.login, bs.query_stock_basic, bs.logout
        else:
            login, query, logout = self._login, self._query, self._logout

        session = login()
        if getattr(session, "error_code", "0") != "0":
            raise RuntimeError(
                f"BaoStock login failed: {getattr(session, 'error_code', '?')} "
                f"{getattr(session, 'error_msg', '')}"
            )
        try:
            result = query()
            if getattr(result, "error_code", "0") != "0":
                raise RuntimeError(
                    f"BaoStock query_stock_basic failed: {getattr(result, 'error_code', '?')} "
                    f"{getattr(result, 'error_msg', '')}"
                )
            fields = list(getattr(result, "fields", ()))
            if not fields:
                raise ValueError("BaoStock query_stock_basic returned no field names")
            count = 0
            while result.next():
                row = dict(zip(fields, result.get_row_data()))
                if str(row.get("type", "")).strip() != "1":
                    continue
                if not row.get("code"):
                    raise ValueError("BaoStock stock row has no code")
                yield row
                count += 1
            if count == 0:
                raise ValueError("BaoStock query_stock_basic returned no stock rows")
        finally:
            logout()
