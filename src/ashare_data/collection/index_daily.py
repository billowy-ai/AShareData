"""Provider adapters and normalization for unadjusted index daily bars."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .daily_bars import _validated_scope
from .protocol import BaseCollector
from ..market_data import normalize_stock_daily
from ..security_master import optional_date


_INDEX_COLUMNS = {
    "trade_date": "date", "open": "open", "high": "high", "low": "low",
    "close": "close", "volume": "volume", "turnover": "amount",
}


def normalize_index_daily(
    records, *, index_code: str, source: str, collected_at,
    start_date: date, end_date: date, columns: Mapping[str, str] | None = None,
    volume_unit: str, turnover_unit: str, adjustment: str = "none",
    max_rows: int | None = None,
):
    """Normalize index bars to index points, shares and CNY."""
    canonical = _validated_scope(index_code, start_date, end_date)
    rows = normalize_stock_daily(
        records, security=canonical, source=source, collected_at=collected_at,
        start_date=start_date, end_date=end_date, columns=columns or _INDEX_COLUMNS,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
        adjustment=adjustment, max_rows=max_rows,
    )
    return [
        {"index_code": row["security_code"], **{
            key: value for key, value in row.items()
            if key not in {"security_code", "source_record_id"}
        }}
        for row in rows
    ]


class IndexDailyCollector(BaseCollector):
    dataset_name = "index_daily"

    def __init__(self, source_id: str, fetch_one: Callable, *, columns: Mapping[str, str],
                 volume_unit: str, turnover_unit: str):
        if source_id not in {"baostock", "akshare", "tqcenter"}:
            raise ValueError("unsupported index-daily source")
        expected = {"baostock": ("share", "CNY"), "akshare": ("lot", "CNY")}
        if source_id in expected and (volume_unit, turnover_unit) != expected[source_id]:
            raise ValueError(
                f"{source_id} index-daily units must be "
                f"volume={expected[source_id][0]}, turnover={expected[source_id][1]}"
            )
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        self.source_id, self.fetch_one = source_id, fetch_one
        self.columns = dict(columns)
        self.volume_unit, self.turnover_unit = volume_unit, turnover_unit

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match index-daily collector")
        if not request.security_codes or request.start_date is None or request.end_date is None:
            raise ValueError("index-daily collection requires index codes and date bounds")
        rows = []
        collected_at = request.parameters.get("collected_at") or datetime.now(timezone.utc)
        for requested_code in request.security_codes:
            code = _validated_scope(requested_code, request.start_date, request.end_date)
            raw = self.fetch_one(code, request.start_date, request.end_date)
            if not raw:
                raise ValueError(f"{self.source_id} returned no index bars for {code}")
            rows.extend(normalize_index_daily(
                raw, index_code=code, source=self.source_id, collected_at=collected_at,
                start_date=request.start_date, end_date=request.end_date,
                columns=self.columns, volume_unit=self.volume_unit,
                turnover_unit=self.turnover_unit, adjustment="none",
                max_rows=request.parameters.get("max_rows"),
            ))
        return rows


class RawIndexDailyCollector(BaseCollector):
    """Preserve provider-native index bars with a canonical identity/date envelope."""

    dataset_name = "index_daily"

    def __init__(self, source_id: str, fetch_one: Callable, *, date_column: str,
                 identity_column: str | None = None):
        if source_id not in {"baostock", "akshare", "tqcenter"}:
            raise ValueError("unsupported index-daily source")
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        if not isinstance(date_column, str) or not date_column:
            raise ValueError("date_column must be non-empty")
        self.source_id, self.fetch_one = source_id, fetch_one
        self.date_column, self.identity_column = date_column, identity_column

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match raw index-daily collector")
        if not request.security_codes or request.start_date is None or request.end_date is None:
            raise ValueError("raw index-daily collection requires index codes and date bounds")
        for requested_code in request.security_codes:
            code = _validated_scope(requested_code, request.start_date, request.end_date)
            raw_rows = self.fetch_one(code, request.start_date, request.end_date)
            if not raw_rows:
                raise ValueError(f"{self.source_id} returned no index bars for {code}")
            expected_provider_code = None
            if self.identity_column == "code":
                base, exchange = code.rsplit(".", 1)
                expected_provider_code = f"{exchange.lower()}.{base}"
            for raw in raw_rows:
                if not isinstance(raw, Mapping):
                    raise TypeError("provider index-bar rows must be mappings")
                day = optional_date(raw.get(self.date_column))
                if day is None or not request.start_date <= day <= request.end_date:
                    raise ValueError(
                        f"{self.source_id} returned an invalid/out-of-range date for {code}"
                    )
                if expected_provider_code and str(raw.get(self.identity_column, "")).lower() != expected_provider_code:
                    raise ValueError(f"{self.source_id} returned a different index than requested: {code}")
                yield {**dict(raw), "index_code": code, "trade_date": day.isoformat()}


def fetch_baostock_index_daily_bars(code: str, start_date: date, end_date: date):
    canonical = _validated_scope(code, start_date, end_date)
    base, exchange = canonical.rsplit(".", 1)
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError("BaoStock is required for live index-daily collection") from exc
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = bs.query_history_k_data_plus(
            f"{exchange.lower()}.{base}", "date,code,open,high,low,close,volume,amount",
            start_date=start_date.isoformat(), end_date=end_date.isoformat(),
            frequency="d", adjustflag="3",
        )
        if result.error_code != "0":
            raise RuntimeError(f"BaoStock index-daily query failed: {result.error_code} {result.error_msg}")
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data())))
        expected = f"{exchange.lower()}.{base}"
        if any(str(row.get("code", "")).lower() != expected for row in rows):
            raise ValueError("BaoStock returned a different index")
        return rows
    finally:
        bs.logout()


def fetch_akshare_index_daily_bars(code: str, start_date: date, end_date: date):
    canonical = _validated_scope(code, start_date, end_date)
    base, _ = canonical.rsplit(".", 1)
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for live index-daily collection") from exc
    fetcher = getattr(ak, "index_zh_hist_em", None)
    if not callable(fetcher):
        # Compatibility with AKShare versions before the 1.20.44 rename.
        fetcher = getattr(ak, "index_zh_a_hist", None)
    if not callable(fetcher):
        raise RuntimeError("AKShare index history API is unavailable (expected index_zh_hist_em)")
    try:
        frame = fetcher(
            symbol=base, period="daily", start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
        )
    except Exception as exc:
        raise RuntimeError(
            f"AKShare index-daily request failed for {canonical}: {type(exc).__name__}: {exc}"
        ) from exc
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no index bars for {canonical}")
    return frame.to_dict(orient="records")



def fetch_tqcenter_index_daily_bars(
    code: str, start_date: date, end_date: date, *, initialize_path: str | Path | None = None,
    include_source_factor: bool = False,
):
    """Fetch one index through the native Windows TQCenter client.

    TQCenter returns a mapping of field names to DataFrames. The DataFrames can
    be oriented either with the requested code in columns or in the index, so
    both layouts are normalized to one record per trading date.
    """
    canonical = _validated_scope(code, start_date, end_date)
    from .tqcenter_client import get_tqcenter_client
    tq = get_tqcenter_client(initialize_path or Path(__file__).resolve())
    try:
        payload = tq.get_market_data(
            field_list=[], stock_list=[canonical],
            start_time=start_date.strftime("%Y%m%d"),
            end_time=end_date.strftime("%Y%m%d"),
            count=0, dividend_type="none", period="1d", fill_data=False,
        )
    except Exception as exc:
        raise RuntimeError(
            f"TQCenter index-daily request failed for {canonical}: {type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(payload, Mapping) or not payload:
        raise ValueError(f"TQCenter returned no index bars for {canonical}")

    field_names = {
        "open":"Open", "high":"High", "low":"Low", "close":"Close",
        "volume":"Volume", "turnover":"Amount",
    }
    if include_source_factor and "ForwardFactor" in payload:
        field_names["source_forward_factor"] = "ForwardFactor"
    if include_source_factor and "VolInStock" in payload:
        field_names["source_vol_in_stock"] = "VolInStock"
    by_date: dict[date, dict[str, Any]] = {}
    for normalized_field, provider_field in field_names.items():
        frame = payload.get(provider_field)
        if frame is None or getattr(frame, "empty", False):
            raise ValueError(f"TQCenter index response is missing field {provider_field}")
        if canonical in getattr(frame, "columns", ()):
            series = frame[canonical]
        elif canonical in getattr(frame, "index", ()):
            series = frame.loc[canonical]
        else:
            raise ValueError(f"TQCenter {provider_field} frame has no {canonical} series")
        if hasattr(series, "items"):
            pairs = series.items()
        elif isinstance(series, Mapping):
            pairs = series.items()
        else:
            raise TypeError(f"TQCenter {provider_field} series is not date-indexed")
        for raw_day, raw_value in pairs:
            day = optional_date(raw_day)
            if day is None or not start_date <= day <= end_date:
                raise ValueError(f"TQCenter returned invalid/out-of-range date {raw_day!r}")
            if hasattr(raw_value, "item"):
                raw_value = raw_value.item()
            by_date.setdefault(day, {"trade_date":day.isoformat()})[normalized_field] = raw_value

    rows = [by_date[day] for day in sorted(by_date)]
    if not rows:
        raise ValueError(f"TQCenter returned no index bars for {canonical}")
    return rows

def baostock_index_collector() -> IndexDailyCollector:
    return IndexDailyCollector("baostock", fetch_baostock_index_daily_bars,
        columns=_INDEX_COLUMNS, volume_unit="share", turnover_unit="CNY")


def akshare_index_collector() -> IndexDailyCollector:
    return IndexDailyCollector("akshare", fetch_akshare_index_daily_bars,
        columns={"trade_date":"日期","open":"开盘","high":"最高","low":"最低",
                 "close":"收盘","volume":"成交量","turnover":"成交额"},
        volume_unit="lot", turnover_unit="CNY")


def tqcenter_index_collector(fetch_one: Callable, *, columns: Mapping[str, str],
                             volume_unit: str, turnover_unit: str) -> IndexDailyCollector:
    return IndexDailyCollector("tqcenter", fetch_one, columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit)


def raw_baostock_index_collector() -> RawIndexDailyCollector:
    return RawIndexDailyCollector(
        "baostock", fetch_baostock_index_daily_bars, date_column="date",
        identity_column="code",
    )


def raw_akshare_index_collector() -> RawIndexDailyCollector:
    return RawIndexDailyCollector(
        "akshare", fetch_akshare_index_daily_bars, date_column="日期",
    )


def raw_tqcenter_index_collector(fetch_one: Callable, *, date_column: str = "trade_date") -> RawIndexDailyCollector:
    return RawIndexDailyCollector("tqcenter", fetch_one, date_column=date_column)
