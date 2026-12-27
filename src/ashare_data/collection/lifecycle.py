"""RAW AKShare exchange delisting-list collector."""
from __future__ import annotations

from .protocol import BaseCollector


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
