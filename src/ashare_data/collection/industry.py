"""Industry classification and industry-index daily data adapters.

Provider taxonomies remain separate. A current classification snapshot is not
backdated into historical membership intervals.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from .protocol import BaseCollector
from ..security_master import optional_date


def fetch_baostock_security_industry(code: str, as_of_date: date, *, api=None):
    """Query one provider-reported industry at a date, retaining its classification."""
    from ..security_master import security_code
    if type(as_of_date) is not date or not isinstance(code, str) or "." not in code:
        raise ValueError("canonical code and a date are required")
    base, exchange = code.strip().upper().rsplit(".", 1)
    canonical = security_code(base, exchange)
    if exchange not in {"SH", "SZ"}:
        raise ValueError("BaoStock industry query supports SH and SZ")
    provider_code = f"{exchange.lower()}.{base}"
    if api is None:
        import baostock as api
    login = api.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        result = api.query_stock_industry(code=provider_code, date=as_of_date.isoformat())
        if result.error_code != "0":
            raise RuntimeError(f"BaoStock industry failed: {result.error_code} {result.error_msg}")
        if not {"updateDate", "code", "industry", "industryClassification"}.issubset(result.fields):
            raise ValueError("BaoStock industry response has missing fields")
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data())))
        if result.error_code != "0" or len(rows) != 1:
            raise ValueError(f"BaoStock industry response must contain one row for {canonical}")
        row = rows[0]
        if str(row["code"]).lower() != provider_code:
            raise ValueError("BaoStock industry response code mismatch")
        reported_date = date.fromisoformat(str(row["updateDate"]))
        if reported_date > as_of_date:
            raise ValueError("BaoStock industry response is later than the requested date")
        return {"security_code": canonical, "requested_date": as_of_date,
                "provider_date": reported_date, "industry": row["industry"] or None,
                "classification": row["industryClassification"] or None,
                "source_endpoint": "query_stock_industry", "source_payload": row}
    finally:
        api.logout()


def _industry_code(value: Any) -> str:
    code = str(value or "").strip()
    if not code or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", code):
        raise ValueError(f"invalid industry_code: {value!r}")
    return code


def _positive_decimal(value: Any, field: str, *, allow_zero: bool = True) -> Decimal:
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc
    if not number.is_finite() or number < 0 or (not allow_zero and number == 0):
        raise ValueError(f"{field} must be finite and non-negative")
    return number


def normalize_industry_master(
    records: Sequence[Mapping[str, Any]], *, classification_system: str,
    classification_version: str, source: str, collected_at: datetime | None = None,
    columns: Mapping[str, str] | None = None, max_rows: int = 5000,
) -> list[dict[str, Any]]:
    """Normalize one taxonomy snapshot without assigning historical validity."""
    if any(not isinstance(value, str) or not value.strip() for value in
           (classification_system, classification_version, source)):
        raise ValueError("classification_system, classification_version and source are required")
    if max_rows < 1:
        raise ValueError("max_rows must be positive")
    mapping = {"industry_code": "industry_code", "industry_name": "industry_name",
               "parent_code": "parent_code", "level": "level"}
    mapping.update(columns or {})
    timestamp = collected_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ValueError("collected_at must be timezone-aware")
    output = []
    seen = set()
    for raw in records:
        if not isinstance(raw, Mapping):
            raise TypeError("industry master rows must be mappings")
        code = _industry_code(raw.get(mapping["industry_code"]))
        name_value = raw.get(mapping["industry_name"])
        name = str(name_value).strip() if name_value not in (None, "") else ""
        if not name:
            raise ValueError(f"industry name is required for {code}")
        if code in seen:
            raise ValueError(f"duplicate industry code: {code}")
        seen.add(code)
        parent_value = raw.get(mapping["parent_code"])
        level_value = raw.get(mapping["level"])
        output.append({
            "classification_system": classification_system,
            "classification_version": classification_version,
            "industry_code": code,
            "industry_name": name,
            "parent_code": _industry_code(parent_value) if parent_value not in (None, "") else None,
            "level": str(level_value).strip() if level_value not in (None, "") else None,
            "source": source,
            "collected_at": timestamp,
        })
        if len(output) > max_rows:
            raise ValueError(f"industry master exceeds max_rows={max_rows}")
    if not output:
        raise ValueError("industry master response is empty")
    return sorted(output, key=lambda row: row["industry_code"])


def normalize_industry_daily(
    records: Sequence[Mapping[str, Any]], *, classification_system: str,
    classification_version: str, industry_code: str, source: str,
    start_date: date, end_date: date, collected_at: datetime | None = None,
    columns: Mapping[str, str] | None = None, volume_unit: str,
    turnover_unit: str = "CNY", max_rows: int = 10000,
) -> list[dict[str, Any]]:
    """Normalize one industry's daily index bars to shares and CNY."""
    if any(not isinstance(value, str) or not value.strip() for value in
           (classification_system, classification_version, source)):
        raise ValueError("classification_system, classification_version and source are required")
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date values")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if volume_unit not in {"share", "lot"} or turnover_unit not in {"CNY", "10k_CNY"}:
        raise ValueError("unsupported industry-daily volume/turnover unit")
    if max_rows < 1:
        raise ValueError("max_rows must be positive")
    code = _industry_code(industry_code)
    mapping = {"trade_date": "trade_date", "open": "open", "high": "high",
               "low": "low", "close": "close", "volume": "volume", "turnover": "turnover"}
    mapping.update(columns or {})
    timestamp = collected_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ValueError("collected_at must be timezone-aware")
    output = []
    seen = set()
    for raw in records:
        if not isinstance(raw, Mapping):
            raise TypeError("industry daily rows must be mappings")
        day = optional_date(raw.get(mapping["trade_date"]))
        if day is None or not start_date <= day <= end_date:
            raise ValueError(f"industry daily date is missing or outside requested range: {day}")
        if day in seen:
            raise ValueError(f"duplicate industry daily date: {day}")
        seen.add(day)
        values = {field: _positive_decimal(raw.get(mapping[field]), field, allow_zero=(field == "volume"))
                  for field in ("open", "high", "low", "close", "volume", "turnover")}
        if values["open"] <= 0 or values["high"] <= 0 or values["low"] <= 0 or values["close"] <= 0:
            raise ValueError("industry OHLC values must be positive")
        if (values["high"] < max(values["open"], values["close"], values["low"])
                or values["low"] > min(values["open"], values["close"])):
            raise ValueError(f"inconsistent industry OHLC values on {day}")
        volume = values["volume"]
        if volume != volume.to_integral_value():
            raise ValueError(f"industry volume must be an integer quantity on {day}")
        if volume_unit == "lot":
            volume *= Decimal(100)
        turnover = values["turnover"]
        if turnover_unit == "10k_CNY":
            turnover *= Decimal(10000)
        output.append({
            "classification_system": classification_system,
            "classification_version": classification_version,
            "industry_code": code,
            "trade_date": day,
            "open": float(values["open"]), "high": float(values["high"]),
            "low": float(values["low"]), "close": float(values["close"]),
            "volume": int(volume), "turnover": float(turnover),
            "source": source,
            "collected_at": timestamp,
        })
        if len(output) > max_rows:
            raise ValueError(f"industry daily sample exceeds max_rows={max_rows}")
    if not output:
        raise ValueError(f"empty industry daily response for {code}")
    return sorted(output, key=lambda row: row["trade_date"])


class IndustryMasterCollector(BaseCollector):
    dataset_name = "industry_master"

    def __init__(self, source_id: str, fetch_all: Callable[[], Sequence[Mapping[str, Any]]], *,
                 classification_system: str, classification_version: str,
                 columns: Mapping[str, str] | None = None):
        if source_id not in {"akshare", "tqcenter", "baostock"}:
            raise ValueError("unsupported industry-master source")
        if not callable(fetch_all):
            raise TypeError("fetch_all must be callable")
        self.source_id, self.fetch_all = source_id, fetch_all
        self.classification_system = classification_system
        self.classification_version = classification_version
        self.columns = dict(columns or {})

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match industry-master collector")
        rows = self.fetch_all()
        if not rows:
            raise ValueError(f"{self.source_id} returned an empty industry master")
        max_rows = request.parameters.get("max_rows", 5000)
        if max_rows < 1 or len(rows) > max_rows:
            raise ValueError(f"industry master exceeds max_rows={max_rows}")
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("provider industry-master rows must be mappings")
            yield dict(row)


class IndustryDailyCollector(BaseCollector):
    dataset_name = "industry_daily"

    def __init__(self, source_id: str, fetch_one: Callable, *,
                 classification_system: str, classification_version: str,
                 columns: Mapping[str, str], volume_unit: str, turnover_unit: str = "CNY"):
        if source_id not in {"akshare", "tqcenter"}:
            raise ValueError("industry-index daily bars are supported by AKShare or injected TQCenter")
        if not callable(fetch_one):
            raise TypeError("fetch_one must be callable")
        if source_id == "akshare" and (volume_unit, turnover_unit) != ("lot", "CNY"):
            raise ValueError("AKShare Eastmoney industry bars use lot volume and CNY turnover")
        self.source_id, self.fetch_one = source_id, fetch_one
        self.classification_system, self.classification_version = classification_system, classification_version
        self.columns = dict(columns)
        self.volume_unit, self.turnover_unit = volume_unit, turnover_unit

    def collect(self, request):
        if request.source_id != self.source_id or request.dataset_name != self.dataset_name:
            raise ValueError("request does not match industry-daily collector")
        codes = request.parameters.get("industry_codes")
        if not isinstance(codes, (list, tuple)) or not codes:
            raise ValueError("industry-daily collection requires parameters.industry_codes")
        if type(request.start_date) is not date or type(request.end_date) is not date:
            raise TypeError("industry-daily collection requires pure date bounds")
        if request.start_date > request.end_date:
            raise ValueError("industry-daily start_date cannot be later than end_date")
        if len(set(codes)) != len(codes):
            raise ValueError("industry_codes must be unique")
        output_count = 0
        max_rows = request.parameters.get("max_rows", 10000)
        for raw_code in codes:
            code = _industry_code(raw_code)
            raw_rows = self.fetch_one(code, request.start_date, request.end_date)
            if not raw_rows:
                raise ValueError(f"{self.source_id} returned no industry bars for {code}")
            seen = set()
            for raw in raw_rows:
                if not isinstance(raw, Mapping):
                    raise TypeError("provider industry-daily rows must be mappings")
                day = optional_date(raw.get(self.columns.get("trade_date", "trade_date")))
                if day is None or not request.start_date <= day <= request.end_date:
                    raise ValueError(f"{self.source_id} returned an out-of-range date for {code}")
                if day in seen:
                    raise ValueError(f"{self.source_id} returned duplicate date {day} for {code}")
                seen.add(day)
                output_count += 1
                if output_count > max_rows:
                    raise ValueError(f"industry daily sample exceeds max_rows={max_rows}")
                yield {**dict(raw), "industry_code": code, "trade_date": day.isoformat()}


def fetch_akshare_industry_master():
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for industry master collection") from exc
    fetcher = getattr(ak, "stock_board_industry_name_em", None)
    if not callable(fetcher):
        raise RuntimeError("AKShare stock_board_industry_name_em is unavailable")
    frame = fetcher()
    if frame is None or getattr(frame, "empty", False):
        raise ValueError("AKShare returned an empty industry master")
    return frame.to_dict(orient="records")


def fetch_akshare_industry_daily(industry_name: str, start_date: date, end_date: date):
    if type(start_date) is not date or type(end_date) is not date or start_date > end_date:
        raise ValueError("valid date bounds are required")
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("AKShare is required for industry daily collection") from exc
    fetcher = getattr(ak, "stock_board_industry_hist_em", None)
    if not callable(fetcher):
        raise RuntimeError("AKShare stock_board_industry_hist_em is unavailable")
    frame = fetcher(symbol=industry_name, period="daily",
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"), adjust="")
    if frame is None or getattr(frame, "empty", False):
        raise ValueError(f"AKShare returned no daily bars for industry {industry_name}")
    return frame.to_dict(orient="records")


def akshare_industry_master_collector() -> IndustryMasterCollector:
    return IndustryMasterCollector(
        "akshare", fetch_akshare_industry_master,
        classification_system="eastmoney_industry", classification_version="provider_current",
        columns={"industry_code": "板块代码", "industry_name": "板块名称"},
    )


def akshare_industry_daily_collector(industry_name_by_code: Mapping[str, str]) -> IndustryDailyCollector:
    def fetch_one(code: str, start: date, end: date):
        try:
            name = industry_name_by_code[code]
        except KeyError as exc:
            raise ValueError(f"industry name is not registered for {code}") from exc
        return fetch_akshare_industry_daily(name, start, end)
    return IndustryDailyCollector(
        "akshare", fetch_one, classification_system="eastmoney_industry",
        classification_version="provider_current",
        columns={"trade_date": "日期", "open": "开盘", "high": "最高", "low": "最低",
                 "close": "收盘", "volume": "成交量", "turnover": "成交额"},
        volume_unit="lot", turnover_unit="CNY",
    )


def tqcenter_industry_master_collector(fetch_all: Callable, *,
                                       classification_system: str,
                                       classification_version: str,
                                       columns: Mapping[str, str]) -> IndustryMasterCollector:
    return IndustryMasterCollector(
        "tqcenter", fetch_all, classification_system=classification_system,
        classification_version=classification_version, columns=columns,
    )


def tqcenter_industry_daily_collector(fetch_one: Callable, *,
                                      classification_system: str,
                                      classification_version: str,
                                      columns: Mapping[str, str],
                                      volume_unit: str, turnover_unit: str) -> IndustryDailyCollector:
    return IndustryDailyCollector(
        "tqcenter", fetch_one, classification_system=classification_system,
        classification_version=classification_version, columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
    )



def select_preferred_industry_daily(
    source_rows: Mapping[str, Sequence[Mapping[str, Any]]], *,
    priority: Sequence[str] = ("tqcenter", "akshare"),
    collected_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Select normalized industry-index fields with TQCenter-first priority."""
    import json
    from collections import defaultdict

    if not source_rows:
        raise ValueError("at least one industry-daily source is required")
    if len(set(priority)) != len(priority) or not priority:
        raise ValueError("priority must contain unique source ids")
    if not set(source_rows).issubset(set(priority)):
        raise ValueError("priority must include every supplied source")
    grouped = defaultdict(dict)
    fields = ("open", "high", "low", "close", "volume", "turnover")
    for source, rows in source_rows.items():
        if source not in {"tqcenter", "akshare"}:
            raise ValueError(f"unsupported industry-daily source: {source}")
        for row in rows:
            if not isinstance(row, Mapping):
                raise TypeError("industry-daily source rows must be mappings")
            key = (
                row.get("classification_system"), row.get("classification_version"),
                row.get("industry_code"), row.get("trade_date"),
            )
            if not all(isinstance(item, str) and item for item in key[:3]) or type(key[3]) is not date:
                raise ValueError("industry daily row requires taxonomy, code and date identity")
            if row.get("source") != source:
                raise ValueError("industry daily row source does not match source_rows key")
            if source in grouped[key]:
                raise ValueError(f"duplicate industry daily row from {source}: {key}")
            grouped[key][source] = row
    if not grouped:
        raise ValueError("no industry daily observations supplied")

    timestamp = collected_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    policy = "priority:" + ">".join(priority)
    output = []
    for key, observations in sorted(grouped.items(), key=lambda item: item[0]):
        sources = [source for source in priority if source in observations]
        chosen, field_sources, conflicts = {}, {}, []
        for field in fields:
            available = {
                source: observations[source].get(field)
                for source in sources if observations[source].get(field) is not None
            }
            if available:
                selected_source = next(source for source in priority if source in available)
                chosen[field] = available[selected_source]
                field_sources[field] = selected_source
            else:
                chosen[field] = None
            numeric = {source: Decimal(str(value)) for source, value in available.items()}
            if len(set(numeric.values())) > 1:
                conflicts.append({
                    "field": field,
                    "values": {source: str(value) for source, value in numeric.items()},
                })
        status = "single_source" if len(sources) == 1 else ("conflict" if conflicts else "supplemented")
        output.append({
            "classification_system": key[0],
            "classification_version": key[1],
            "industry_code": key[2],
            "trade_date": key[3],
            **chosen,
            "source_ids_json": json.dumps(sources, ensure_ascii=False, separators=(",", ":")),
            "field_sources_json": json.dumps(field_sources, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            "conflicts_json": json.dumps(conflicts, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            "reconciliation_status": status,
            "selection_policy": policy,
            "collected_at": timestamp,
        })
    return output


def audit_industry_daily_coverage(
    source_rows: Mapping[str, Sequence[Mapping[str, Any]]], *,
    expected_trade_dates: Sequence[date],
    industry_ranges: Mapping[tuple[str, str, str], tuple[date, date | None]],
    calendar_baseline_complete: bool,
    sample_limit: int = 20,
    include_missing_dates: bool = False,
) -> dict[str, Any]:
    """Audit taxonomy/version/industry/date pairs against the verified CN calendar."""
    import json

    if not source_rows or not industry_ranges:
        raise ValueError("industry source rows and industry_ranges must be non-empty")
    if isinstance(sample_limit, bool) or not isinstance(sample_limit, int) or sample_limit < 1:
        raise ValueError("sample_limit must be positive")
    if not isinstance(calendar_baseline_complete, bool):
        raise TypeError("calendar_baseline_complete must be boolean")
    if not isinstance(include_missing_dates, bool):
        raise TypeError("include_missing_dates must be boolean")
    requested_dates = list(expected_trade_dates)
    if not requested_dates or any(type(day) is not date for day in requested_dates):
        raise ValueError("expected_trade_dates must contain valid dates")
    if len(requested_dates) != len(set(requested_dates)):
        raise ValueError("expected_trade_dates contains duplicates")
    dates = sorted(requested_dates)
    expected = set()
    for identity, bounds in industry_ranges.items():
        if len(identity) != 3 or not all(isinstance(item, str) and item for item in identity):
            raise ValueError("industry range key must be (classification_system, version, industry_code)")
        if len(bounds) != 2:
            raise ValueError("industry range must be (valid_from, valid_to)")
        start, end = bounds
        if type(start) is not date or (end is not None and type(end) is not date):
            raise ValueError("industry validity bounds must be dates")
        if end is not None and start >= end:
            raise ValueError("industry validity interval must be half-open and non-empty")
        expected.update((identity[0], identity[1], identity[2], day)
                        for day in dates if day >= start and (end is None or day < end))
    if not expected:
        raise ValueError("no expected industry/date pairs in the requested range")

    expected_by_industry: dict[tuple[str, str, str], int] = defaultdict(int)
    for system, version, code, _day in expected:
        expected_by_industry[(system, version, code)] += 1

    reports = {}
    any_missing = any_out = False
    for source, rows in source_rows.items():
        seen, out = set(), []
        seen_by_industry: dict[tuple[str, str, str], int] = defaultdict(int)
        out_by_industry: dict[tuple[str, str, str], int] = defaultdict(int)
        for row in rows:
            key = (
                row.get("classification_system"), row.get("classification_version"),
                row.get("industry_code"), row.get("trade_date"),
            )
            if type(key[3]) is not date or not all(isinstance(item, str) and item for item in key[:3]):
                raise ValueError(f"{source} industry rows have invalid identity")
            if key in seen:
                raise ValueError(f"duplicate industry daily row for {source}: {key}")
            seen.add(key)
            identity = key[:3]
            if key not in expected:
                out.append(key)
                out_by_industry[identity] += 1
            else:
                seen_by_industry[identity] += 1
        missing = expected - seen
        industry_coverage = []
        for identity in sorted(industry_ranges):
            expected_count = expected_by_industry.get(identity, 0)
            observed_count = seen_by_industry.get(identity, 0)
            missing_count = expected_count - observed_count
            industry_item = {
                "classification_system": identity[0],
                "classification_version": identity[1],
                "industry_code": identity[2],
                "expected_rows": expected_count,
                "observed_rows": observed_count,
                "missing_rows": missing_count,
                "out_of_scope_rows": out_by_industry.get(identity, 0),
                "coverage_ratio": round(observed_count / expected_count, 8) if expected_count else None,
            }
            if include_missing_dates:
                industry_item["missing_trade_dates"] = [
                    day.isoformat() for system, version, code, day in sorted(missing)
                    if (system, version, code) == identity
                ]
            industry_coverage.append(industry_item)
        missing_industry_count = sum(item["missing_rows"] > 0 for item in industry_coverage)
        fully_missing_industry_count = sum(
            item["expected_rows"] > 0 and item["observed_rows"] == 0
            for item in industry_coverage
        )
        any_missing = any_missing or bool(missing)
        any_out = any_out or bool(out)
        reports[source] = {
            "expected_rows": len(expected), "observed_rows": len(seen),
            "missing_rows": len(missing), "out_of_scope_rows": len(out),
            "coverage_ratio": round((len(expected)-len(missing))/len(expected), 8),
            "missing_industry_count": missing_industry_count,
            "fully_missing_industry_count": fully_missing_industry_count,
            "industry_coverage": industry_coverage,
            "missing_samples": [
                {"classification_system":a,"classification_version":b,"industry_code":c,"trade_date":d.isoformat()}
                for a,b,c,d in sorted(missing)[:sample_limit]
            ],
            "out_of_scope_samples": [
                {"classification_system":a,"classification_version":b,"industry_code":c,"trade_date":d.isoformat()}
                for a,b,c,d in sorted(out)[:sample_limit]
            ],
        }
    status = (
        "coverage_gap" if any_missing or any_out
        else ("calendar_baseline_unverified" if not calendar_baseline_complete else "complete")
    )
    return {
        "status": status, "expected_industry_date_pairs": len(expected),
        "expected_trade_date_count": len(dates),
        "expected_start_date": dates[0].isoformat(),
        "expected_end_date": dates[-1].isoformat(),
        "calendar_baseline_complete": bool(calendar_baseline_complete),
        "sources": reports,
    }
