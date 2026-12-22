"""Market-calendar and security trading-status normalization."""
from __future__ import annotations
from datetime import date, datetime, timezone
from hashlib import sha256
from typing import Any, Iterable, Mapping
from .security_master import optional_date, security_code
_MARKETS={"CN","HK","US"}
_STATUS_TYPES={"suspended","resumed","temporary_halt","other"}
def _bool_value(value:Any)->bool:
    if isinstance(value,bool): return value
    if value in (1,"1","true","True","OPEN","open","交易"): return True
    if value in (0,"0","false","False","CLOSED","closed","休市"): return False
    raise ValueError(f"unsupported is_open value: {value!r}")
def normalize_trade_calendar(records:Iterable[Mapping[str,Any]],*,market:str,source:str,collected_at:datetime,start_date:date,end_date:date,date_column:str="trade_date",open_column:str="is_open",max_rows:int|None=None)->list[dict[str,Any]]:
    market=str(market).strip().upper()
    if market not in _MARKETS: raise ValueError("market must be CN, HK or US")
    if start_date>end_date: raise ValueError("start_date cannot be later than end_date")
    if max_rows is not None and max_rows<1: raise ValueError("max_rows must be positive when provided")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    rows=[]; seen=set()
    for raw in records:
        day=optional_date(raw.get(date_column))
        if day is None: raise ValueError("calendar record is missing trade_date")
        if not start_date<=day<=end_date: raise ValueError(f"calendar date {day} is outside requested range")
        if day in seen: raise ValueError(f"duplicate calendar date: {day}")
        seen.add(day); rows.append({"market":market,"trade_date":day,"is_open":_bool_value(raw.get(open_column)),"source":source,"collected_at":collected_at.astimezone(timezone.utc)})
        if max_rows is not None and len(rows)>max_rows: raise ValueError(f"calendar sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda row:row["trade_date"])
def reconcile_market_trade_calendar(source_records:Mapping[str,Iterable[Mapping[str,Any]]],*,market:str,collected_at:datetime,start_date:date,end_date:date,primary_source:str="baostock")->tuple[list[dict[str,Any]],list[dict[str,Any]]]:
    if primary_source not in source_records: raise ValueError(f"primary source {primary_source!r} is required")
    observations={}; warnings=[]
    # Deterministic precedence: primary source, BaoStock explicit open/closed evidence, then open-date-only supplements.
    for source in sorted(source_records, key=lambda item: (item != primary_source, item != "baostock", item)):
        records = source_records[source]
        normalized=normalize_trade_calendar(records,market=market,source=source,collected_at=collected_at,start_date=start_date,end_date=end_date,date_column="calendar_date",open_column="is_trading_day")
        for row in normalized:
            day=row["trade_date"]
            if source==primary_source: observations[day]={"is_open":row["is_open"],"sources":{source}}
            elif primary_source == "tqcenter" and source == "baostock" and not row["is_open"]:
                # TQCenter returns open dates only. BaoStock supplies explicit
                # closed dates for the complete calendar representation.
                day = row["trade_date"]
                if day not in observations:
                    observations[day] = {"is_open": False, "sources": {source}}
                elif observations[day]["is_open"]:
                    warnings.append({"market": market.upper(), "trade_date": day.isoformat(),
                                     "warning": "supplementary_closed_conflicts_with_primary_open",
                                     "primary_source": primary_source, "supplementary_source": source})
            elif row["is_open"]:
                current=observations.get(day)
                if current is None:
                    observations[day]={"is_open":True,"sources":{source}}
                    warnings.append({"market": market.upper(), "trade_date": day.isoformat(),
                                     "warning": "primary_date_missing",
                                     "primary_source": primary_source, "supplementary_source": source})
                elif current["is_open"]: current["sources"].add(source)
                else: warnings.append({"market":market.upper(),"trade_date":day.isoformat(),"warning":"supplementary_open_conflicts_with_explicit_closed","primary_source":primary_source,"closed_source":"+ ".join(sorted(current["sources"])),"supplementary_source":source})
    rows=[{"market":market.upper(),"trade_date":day,"is_open":v["is_open"],"source":"+ ".join(sorted(v["sources"])).replace("+ ","+"),"collected_at":collected_at.astimezone(timezone.utc)} for day,v in sorted(observations.items())]
    return rows,warnings
def audit_trade_calendar_coverage(
    source_records: Mapping[str, Iterable[Mapping[str, Any]]],
    calendar_rows: Iterable[Mapping[str, Any]],
    *,
    market: str,
    start_date: date,
    end_date: date,
    baseline_source: str = "baostock",
) -> dict[str, Any]:
    """Describe observed coverage without treating absent dates as closed days.

    BaoStock is the current explicit open/closed baseline. TQCenter and AKShare
    are open-date observations; their missing dates are always reported unknown.
    """
    market = str(market).strip().upper()
    if market not in _MARKETS:
        raise ValueError("market must be CN, HK or US")
    if start_date > end_date:
        raise ValueError("start_date cannot be later than end_date")
    if baseline_source not in source_records:
        raise ValueError(f"baseline source {baseline_source!r} is required")

    requested = (end_date - start_date).days + 1
    expected_dates = {date.fromordinal(start_date.toordinal() + offset) for offset in range(requested)}
    source_report: dict[str, dict[str, Any]] = {}
    for source, records in sorted(source_records.items()):
        normalized = normalize_trade_calendar(
            records, market=market, source=source,
            collected_at=datetime.now(timezone.utc), start_date=start_date,
            end_date=end_date, date_column="calendar_date",
            open_column="is_trading_day",
        )
        observed = {row["trade_date"]: row["is_open"] for row in normalized}
        missing = expected_dates - set(observed)
        source_report[source] = {
            "observed_dates": len(observed),
            "open_dates": sum(observed.values()),
            "closed_dates": sum(not value for value in observed.values()),
            "unobserved_dates": len(missing),
            "unobserved_date_samples": [day.isoformat() for day in sorted(missing)[:20]],
        }

    published_dates = {
        optional_date(row.get("trade_date"))
        for row in calendar_rows
        if optional_date(row.get("trade_date")) is not None
    }
    if any(day not in expected_dates for day in published_dates):
        raise ValueError("published calendar contains dates outside requested range")
    unknown = expected_dates - published_dates
    baseline = source_report[baseline_source]
    return {
        "market": market,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "requested_calendar_days": requested,
        "published_dates": len(published_dates),
        "published_coverage_ratio": round(len(published_dates) / requested, 6),
        "unknown_dates": len(unknown),
        "unknown_date_samples": [day.isoformat() for day in sorted(unknown)[:20]],
        "baseline_source": baseline_source,
        "baseline_observed_dates": baseline["observed_dates"],
        "baseline_unobserved_dates": baseline["unobserved_dates"],
        "baseline_coverage_ratio": round(baseline["observed_dates"] / requested, 6),
        "sources": source_report,
        "absence_means_closed": False,
    }


def is_market_open(calendar_rows:Iterable[Mapping[str,Any]],market:str,trade_date:date)->bool|None:
    matches=[row["is_open"] for row in calendar_rows if row["market"]==market.upper() and row["trade_date"]==trade_date]
    if len(matches)>1: raise ValueError("ambiguous market calendar date")
    return matches[0] if matches else None
def _status_event_id(code:str,status_type:str,effective:date,source:str,record_id:str|None)->str:
    return sha256("|".join((code,status_type,effective.isoformat(),source,record_id or "")).encode()).hexdigest()
def normalize_trading_status_events(records:Iterable[Mapping[str,Any]],*,source:str,collected_at:datetime,security_code_value:str|None=None,max_rows:int=100)->list[dict[str,Any]]:
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1: raise ValueError("max_rows must be a positive integer")
    expected=None
    if security_code_value:
        base,exchange=security_code_value.rsplit(".",1); expected=security_code(base,exchange)
    rows=[]; seen=set()
    for raw in records:
        code=raw.get("security_code",expected)
        if not isinstance(code,str) or "." not in code: raise ValueError("security_code is required")
        base,exchange=code.rsplit(".",1); code=security_code(base,exchange)
        if expected and code!=expected: raise ValueError("trading-status response contains a different security")
        status_type=str(raw.get("status_type","")).strip().lower()
        if status_type not in _STATUS_TYPES: raise ValueError(f"unsupported status_type: {status_type}")
        effective=optional_date(raw.get("effective_date"))
        if effective is None: raise ValueError("effective_date is required")
        end=optional_date(raw.get("end_date"))
        if end is not None and end<=effective: raise ValueError("end_date must be later than effective_date")
        record_id=raw.get("source_record_id"); event_id=_status_event_id(code,status_type,effective,source,record_id)
        if event_id in seen: raise ValueError(f"duplicate trading-status event: {event_id}")
        seen.add(event_id); rows.append({"event_id":event_id,"security_code":code,"status_type":status_type,"announcement_date":optional_date(raw.get("announcement_date")),"effective_date":effective,"end_date":end,"reason":raw.get("reason"),"source":source,"source_record_id":record_id,"collected_at":collected_at.astimezone(timezone.utc)})
        if len(rows)>max_rows: raise ValueError(f"trading-status sample exceeds max_rows={max_rows}")
    return sorted(rows,key=lambda row:(row["effective_date"],row["event_id"]))
def is_security_suspended(events:Iterable[Mapping[str,Any]],security_code_value:str,as_of:date)->bool|None:
    relevant=[row for row in events if row["security_code"]==security_code_value and row["effective_date"]<=as_of and row["status_type"] in {"suspended","resumed"}]
    if not relevant: return None
    latest_date = max(row["effective_date"] for row in relevant)
    latest_rows = [row for row in relevant if row["effective_date"] == latest_date]
    states = {row["status_type"] for row in latest_rows}
    if len(states) != 1:
        raise ValueError(
            f"ambiguous same-day trading-status events for {security_code_value} on {latest_date}"
        )
    latest_state = next(iter(states))
    end_dates = {row.get("end_date") for row in latest_rows}
    if len(end_dates) > 1:
        raise ValueError(
            f"ambiguous suspension end dates for {security_code_value} on {latest_date}"
        )
    if latest_state != "suspended":
        return False
    end_date = next(iter(end_dates))
    return end_date is None or as_of < end_date



def build_trade_calendar_health_report(
    coverage_report: Mapping[str, Any],
    conflict_warnings: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build a deterministic health summary from observed calendar evidence.

    Unknown dates are never reclassified as closed. The report separates
    baseline coverage gaps from cross-source conflicts so downstream monitors
    can choose their own alert thresholds.
    """
    if not isinstance(coverage_report, Mapping):
        raise TypeError("coverage_report must be a mapping")
    required = {
        "requested_calendar_days", "published_dates", "unknown_dates",
        "baseline_source", "baseline_observed_dates", "baseline_unobserved_dates",
        "sources",
    }
    missing = required - set(coverage_report)
    if missing:
        raise ValueError(f"coverage_report is missing fields: {sorted(missing)}")
    requested = coverage_report["requested_calendar_days"]
    if not isinstance(requested, int) or isinstance(requested, bool) or requested <= 0:
        raise ValueError("requested_calendar_days must be a positive integer")
    warnings = [dict(item) for item in conflict_warnings]
    unknown = int(coverage_report["unknown_dates"])
    baseline_missing = int(coverage_report["baseline_unobserved_dates"])
    if unknown < 0 or baseline_missing < 0:
        raise ValueError("coverage counts cannot be negative")
    findings = []
    if baseline_missing:
        findings.append({
            "code": "baseline_coverage_gap", "severity": "error",
            "count": baseline_missing,
            "message": "Baseline source did not observe every requested calendar date.",
        })
    if unknown:
        findings.append({
            "code": "published_calendar_unknown_dates", "severity": "warning",
            "count": unknown,
            "message": "Some requested dates have no published open/closed evidence; they remain unknown.",
        })
    if warnings:
        findings.append({
            "code": "source_conflicts_or_supplements", "severity": "warning",
            "count": len(warnings),
            "message": "Source disagreement or supplementary observations require review.",
        })
    status = "error" if baseline_missing else ("warning" if findings else "healthy")
    return {
        "report_version": "1.0.0",
        "status": status,
        "market": coverage_report.get("market"),
        "requested_start_date": coverage_report.get("requested_start_date"),
        "requested_end_date": coverage_report.get("requested_end_date"),
        "requested_calendar_days": requested,
        "published_dates": int(coverage_report["published_dates"]),
        "unknown_dates": unknown,
        "baseline_source": coverage_report["baseline_source"],
        "baseline_observed_dates": int(coverage_report["baseline_observed_dates"]),
        "baseline_unobserved_dates": baseline_missing,
        "findings": findings,
        "conflict_warning_count": len(warnings),
        "conflict_warnings": warnings,
        "absence_means_closed": False,
    }
