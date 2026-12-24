"""AKShare/Eastmoney raw shareholder and corporate-activity collectors."""
from __future__ import annotations
import hashlib, json, math
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from ..security_master import security_code
from .protocol import BaseCollector, CollectionRequest

_ENDPOINTS = {
    "top10_holders": "stock_gdfx_holding_detail_em",
    "free_top10_holders": "stock_gdfx_free_holding_detail_em",
    "restricted_release": "stock_restricted_release_detail_em",
    "block_trade": "stock_dzjy_mrmx",
}
_HOLDER_TYPES = ("个人", "基金", "QFII", "社保", "券商", "信托")
_CHANGE_TYPES = ("新进", "增加", "不变", "减少")


def _safe(value: Any):
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item"):
        return _safe(value.item())
    if isinstance(value, Mapping):
        return {str(k): _safe(v) for k,v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(x) for x in value]
    return str(value)


def _rows(value):
    if value is None or getattr(value,"empty",False):
        return []
    if hasattr(value,"to_dict"):
        value=value.to_dict(orient="records")
    if isinstance(value,Mapping):
        value=[value]
    if isinstance(value,(str,bytes)):
        raise TypeError("AKShare activity result must be row records")
    return [dict(x) for x in value]


def _date(value):
    if value is None or str(value).strip() in {"","nan","NaT","None"}:
        return None
    if isinstance(value,datetime): return value.date()
    if type(value) is date: return value
    text=str(value).strip()
    if len(text)==8 and text.isdigit():
        text=f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return date.fromisoformat(text[:10])


def _canonical_stock_code(value):
    if value is None: return None
    text=str(value).strip().split(".")[0]
    if text.endswith(".0"): text=text[:-2]
    if not text.isdigit(): return None
    base=text.zfill(6)
    if base.startswith("6"): exchange="SH"
    elif base.startswith(("0","3")): exchange="SZ"
    elif base.startswith(("4","8")): exchange="BJ"
    else: return None
    return security_code(base,exchange)


def _raw_record(row, *, record_type, endpoint, source_id="akshare"):
    code_value = row.get("股票代码", row.get("证券代码", row.get("SECURITY_CODE")))
    code = _canonical_stock_code(code_value)
    report_period = _date(row.get("报告期"))
    announcement = _date(row.get("公告日", row.get("公告日期")))
    effective = _date(row.get("解禁时间", row.get("交易日期"))) if record_type in {"restricted_release", "block_trade"} else None
    safe = _safe(row)
    identity = json.dumps(
        {"record_type":record_type,"endpoint":endpoint,"security_code":code,"row":safe},
        ensure_ascii=False,sort_keys=True,separators=(",",":"),
    )
    digest=hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return {
        "record_type":record_type,"security_code":code,
        "report_period":report_period.isoformat() if report_period else None,
        "announcement_date":announcement.isoformat() if announcement else None,
        "effective_date":effective.isoformat() if effective else None,
        "source_record_id":f"akshare-activity:{digest}",
        "source_endpoint":endpoint,"upstream_provider":"eastmoney",
        "source_payload":safe,"source_id":source_id,
    }


def fetch_akshare_shareholder_activity(
    api, *, event_types, report_dates=(), start_date=None, end_date=None,
    holder_types=_HOLDER_TYPES, change_types=_CHANGE_TYPES,
    max_rows_per_call=200000, max_total_rows=1000000,
):
    if not event_types or set(event_types)-set(_ENDPOINTS):
        raise ValueError(f"event_types must be selected from {sorted(_ENDPOINTS)}")
    if isinstance(max_rows_per_call,bool) or not isinstance(max_rows_per_call,int) or max_rows_per_call<1:
        raise ValueError("max_rows_per_call must be positive")
    if isinstance(max_total_rows,bool) or not isinstance(max_total_rows,int) or max_total_rows<1:
        raise ValueError("max_total_rows must be positive")
    normalized_dates=[]
    for raw_date in report_dates:
        parsed=_date(raw_date)
        normalized_dates.append(parsed.strftime("%Y%m%d"))
    output=[]
    def add(rows,record_type,endpoint):
        if len(rows)>max_rows_per_call:
            raise ValueError(f"{endpoint} returned more than max_rows_per_call")
        output.extend(_raw_record(row,record_type=record_type,endpoint=endpoint) for row in rows)
        if len(output)>max_total_rows:
            raise ValueError("AKShare shareholder activity exceeds max_total_rows")
    for report_date in normalized_dates:
        _date(report_date)
        if "free_top10_holders" in event_types:
            endpoint=_ENDPOINTS["free_top10_holders"]
            add(_rows(api.stock_gdfx_free_holding_detail_em(date=report_date)), "free_top10_holder",endpoint)
        if "top10_holders" in event_types:
            endpoint=_ENDPOINTS["top10_holders"]
            for holder_type in holder_types:
                if holder_type not in _HOLDER_TYPES: raise ValueError(f"invalid holder type: {holder_type}")
                for change_type in change_types:
                    if change_type not in _CHANGE_TYPES: raise ValueError(f"invalid holder change type: {change_type}")
                    rows=_rows(api.stock_gdfx_holding_detail_em(
                        date=report_date,indicator=holder_type,symbol=change_type,
                    ))
                    add(rows,"top10_holder",endpoint)
    if "restricted_release" in event_types:
        if start_date is None or end_date is None: raise ValueError("restricted_release requires start_date/end_date")
        endpoint=_ENDPOINTS["restricted_release"]
        add(_rows(api.stock_restricted_release_detail_em(
            start_date=start_date,end_date=end_date,
        )),"restricted_release",endpoint)
    if "block_trade" in event_types:
        if start_date is None or end_date is None: raise ValueError("block_trade requires start_date/end_date")
        endpoint=_ENDPOINTS["block_trade"]
        add(_rows(api.stock_dzjy_mrmx(
            symbol="A股",start_date=start_date,end_date=end_date,
        )),"block_trade",endpoint)
    if not output: raise ValueError("AKShare shareholder activity collection returned no rows")
    identities=[row["source_record_id"] for row in output]
    if len(identities)!=len(set(identities)):
        raise ValueError("duplicate AKShare shareholder activity source_record_id")
    return output


class AKShareShareholderActivityCollector(BaseCollector):
    source_id="akshare"
    dataset_name="shareholder_activity_raw"
    def __init__(self,api=None):
        self.api=api
    def collect(self,request:CollectionRequest):
        if request.source_id!=self.source_id or request.dataset_name!=self.dataset_name:
            raise ValueError("request does not match AKShare shareholder activity collector")
        api=self.api
        if api is None:
            import akshare as api
        yield from fetch_akshare_shareholder_activity(
            api,event_types=request.parameters.get("event_types",[]),
            report_dates=request.parameters.get("report_dates",[]),
            start_date=request.parameters.get("start_date"),
            end_date=request.parameters.get("end_date"),
            holder_types=request.parameters.get("holder_types",_HOLDER_TYPES),
            change_types=request.parameters.get("change_types",_CHANGE_TYPES),
            max_rows_per_call=request.parameters.get("max_rows_per_call",200000),
            max_total_rows=request.parameters.get("max_total_rows",1000000),
        )
