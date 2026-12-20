"""Daily-bar provider adapters; live-test scope belongs to smoke callers."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, timezone
from typing import Any

from ..market_data import normalize_stock_daily
from ..security_master import security_code
from .protocol import BaseCollector


def _validated_scope(code: str, start_date: date, end_date: date) -> str:
    # datetime is a date subclass, but accepting it would introduce timezone and
    # time-of-day ambiguity into an exchange-local date interval.
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if not isinstance(code, str) or "." not in code:
        raise ValueError("exactly one security code with exchange suffix is required")
    base, exchange = code.strip().upper().rsplit(".", 1)
    return security_code(base, exchange)


class DailyBarsCollector(BaseCollector):
    """Adapt one provider's one-symbol response into normalized stock_daily rows."""

    dataset_name = "stock_daily"

    def __init__(
        self,
        source_id: str,
        fetch_one: Callable[[str, date, date], list[Mapping[str, Any]]],
        *,
        columns: Mapping[str, str],
        volume_unit: str,
        turnover_unit: str,
    ) -> None:
        if source_id not in {"baostock", "akshare", "tqcenter"}:
            raise ValueError("unsupported daily-bars source")
        expected_units = {
            "baostock": ("share", "CNY"),
            "akshare": ("lot", "CNY"),
        }
        if source_id in expected_units and (volume_unit, turnover_unit) != expected_units[source_id]:
            raise ValueError(
                f"{source_id} daily-bars units must be "
                f"volume={expected_units[source_id][0]}, turnover={expected_units[source_id][1]}"
            )
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        self.source_id = source_id
        self.fetch_one = fetch_one
        self.columns = dict(columns)
        self.volume_unit = volume_unit
        self.turnover_unit = turnover_unit

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match daily-bars collector")
        if not request.security_codes:
            raise ValueError("daily-bars collector requires at least one security")
        if request.start_date is None or request.end_date is None:
            raise ValueError("daily-bars collector requires start_date and end_date")
        max_rows = request.parameters.get("max_rows")
        rows = []
        for requested_code in request.security_codes:
            code = _validated_scope(requested_code, request.start_date, request.end_date)
            raw = self.fetch_one(code, request.start_date, request.end_date)
            normalized = normalize_stock_daily(raw, security=code, source=self.source_id,
                collected_at=datetime.now(timezone.utc), start_date=request.start_date,
                end_date=request.end_date, columns=self.columns, volume_unit=self.volume_unit,
                turnover_unit=self.turnover_unit, adjustment="none", max_rows=max_rows)
            if not normalized:
                raise ValueError(f"{self.source_id} returned no daily bars for {code}")
            rows.extend(normalized)
        return rows


def fetch_baostock_daily_bars(code: str, start_date: date, end_date: date):
    """Fetch one BaoStock security; adjustflag=3 explicitly requests unadjusted bars."""
    canonical = _validated_scope(code, start_date, end_date)
    base, exchange = canonical.rsplit(".", 1)
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live daily-bars collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_history_k_data_plus(
            f"{exchange.lower()}.{base}",
            "date,code,open,high,low,close,volume,amount",
            start_date=start_date.isoformat(), end_date=end_date.isoformat(),
            frequency="d", adjustflag="3",
        )
        if result.error_code != "0":
            raise RuntimeError(
                f"BaoStock daily-bars query failed: {result.error_code} {result.error_msg}"
            )
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data())))
        expected_code = f"{exchange.lower()}.{base}"
        for row in rows:
            if str(row.get("code", "")).lower() != expected_code:
                raise ValueError("BaoStock returned a different security")
        return rows
    finally:
        bs.logout()


def fetch_akshare_daily_bars(code: str, start_date: date, end_date: date):
    """Fetch one AKShare Eastmoney daily-history response, explicitly unadjusted."""
    canonical = _validated_scope(code, start_date, end_date)
    base, _ = canonical.rsplit(".", 1)
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for live daily-bars collection") from exc
    try:
        frame = ak.stock_zh_a_hist_em(
            symbol=base, period="daily",
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"), adjust="",
        )
    except Exception as exc:
        raise RuntimeError(
            f"AKShare daily-bars request failed for {canonical}: {type(exc).__name__}: {exc}"
        ) from exc
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no daily bars for {canonical}")
    return frame.to_dict(orient="records")


def baostock_collector() -> DailyBarsCollector:
    return DailyBarsCollector(
        "baostock", fetch_baostock_daily_bars,
        columns={"trade_date":"date","open":"open","high":"high","low":"low",
                 "close":"close","volume":"volume","turnover":"amount"},
        volume_unit="share", turnover_unit="CNY",
    )


def akshare_collector() -> DailyBarsCollector:
    return DailyBarsCollector(
        "akshare", fetch_akshare_daily_bars,
        columns={"trade_date":"日期","open":"开盘","high":"最高","low":"最低",
                 "close":"收盘","volume":"成交量","turnover":"成交额"},
        volume_unit="lot", turnover_unit="CNY",
    )


def tqcenter_collector(
    fetch_one: Callable[[str, date, date], list[Mapping[str, Any]]],
    *, columns: Mapping[str, str], volume_unit: str, turnover_unit: str,
) -> DailyBarsCollector:
    """Build an injected TQCenter adapter; CI never launches/connects the Windows app."""
    return DailyBarsCollector(
        "tqcenter", fetch_one, columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
    )


class RawDailyBarsCollector(BaseCollector):
    """Persist provider-native daily bars while adding canonical request identity.

    The RAW layer keeps all source fields unchanged and adds only the canonical
    security_code/trade_date envelope required for scope checks and later mapping.
    """

    dataset_name = "stock_daily"

    def __init__(self, source_id: str, fetch_one, *, date_column: str):
        if source_id not in {"baostock", "akshare", "tqcenter"}:
            raise ValueError("unsupported daily-bars source")
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        if not isinstance(date_column, str) or not date_column:
            raise ValueError("date_column must be non-empty")
        self.source_id = source_id
        self.fetch_one = fetch_one
        self.date_column = date_column

    def collect(self, request):
        from ..security_master import optional_date

        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match raw daily-bars collector")
        if not request.security_codes or request.start_date is None or request.end_date is None:
            raise ValueError("raw daily-bars collection requires securities and date bounds")
        for requested_code in request.security_codes:
            code = _validated_scope(requested_code, request.start_date, request.end_date)
            raw_rows = self.fetch_one(code, request.start_date, request.end_date)
            if not raw_rows:
                raise ValueError(f"{self.source_id} returned no daily bars for {code}")
            for raw in raw_rows:
                if not isinstance(raw, Mapping):
                    raise TypeError("provider daily-bar rows must be mappings")
                day = optional_date(raw.get(self.date_column))
                if day is None or not request.start_date <= day <= request.end_date:
                    raise ValueError(f"{self.source_id} returned an invalid/out-of-range date for {code}")
                yield {**dict(raw), "security_code": code, "trade_date": day.isoformat()}


def raw_baostock_collector() -> RawDailyBarsCollector:
    return RawDailyBarsCollector("baostock", fetch_baostock_daily_bars, date_column="date")


def raw_akshare_collector() -> RawDailyBarsCollector:
    return RawDailyBarsCollector("akshare", fetch_akshare_daily_bars, date_column="日期")


def raw_tqcenter_collector(fetch_one, *, date_column: str = "trade_date") -> RawDailyBarsCollector:
    return RawDailyBarsCollector("tqcenter", fetch_one, date_column=date_column)


def fetch_tqcenter_daily_bars(
    code: str, start_date: date, end_date: date, *, initialize_path=None,
):
    """Fetch one unadjusted stock daily series using the native TQCenter client.

    The get_market_data extraction is shared with the index adapter because the
    provider returns the same field-to-DataFrame structure for both instruments.
    """
    from .index_daily import fetch_tqcenter_index_daily_bars

    return fetch_tqcenter_index_daily_bars(
        code, start_date, end_date, initialize_path=initialize_path,
        include_source_factor=True,
    )


def raw_tqcenter_native_collector(*, initialize_path=None) -> RawDailyBarsCollector:
    """Collect unadjusted native bars with the provider factor retained in RAW."""
    return RawDailyBarsCollector(
        "tqcenter",
        lambda code, start, end: fetch_tqcenter_daily_bars(
            code, start, end, initialize_path=initialize_path,
        ),
        date_column="trade_date",
    )


def tqcenter_native_collector(
    *, volume_unit: str = "share", turnover_unit: str = "10k_CNY", initialize_path=None,
) -> DailyBarsCollector:
    """Build the native Windows TQCenter stock collector.

    The local get_market_data documentation specifies shares and 10,000 CNY
    for A-share volume and amount. Overrides support other client conventions.
    The source factor is retained by the RAW collector only.
    """
    return DailyBarsCollector(
        "tqcenter",
        lambda code, start, end: fetch_tqcenter_daily_bars(
            code, start, end, initialize_path=initialize_path,
        ),
        columns={
            "trade_date": "trade_date", "open": "open", "high": "high",
            "low": "low", "close": "close", "volume": "volume",
            "turnover": "turnover",
        },
        volume_unit=volume_unit, turnover_unit=turnover_unit,
    )
