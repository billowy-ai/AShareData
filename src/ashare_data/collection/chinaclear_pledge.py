"""ChinaClear weekly pledge-ratio snapshot RAW collector."""
from __future__ import annotations
import hashlib,json,math
from collections.abc import Mapping
from datetime import date,datetime
from decimal import Decimal
from io import BytesIO
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from ..security_master import security_code
from .protocol import BaseCollector,CollectionRequest

_EARLIEST=date(2018,3,9)


def _day(value):
    if isinstance(value,datetime): return value.date()
    if type(value) is date: return value
    text=str(value).strip()
    if len(text)==8 and text.isdigit(): text=f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return date.fromisoformat(text[:10])


def _safe(value:Any):
    if value is None or isinstance(value,(str,int,bool)): return value
    if isinstance(value,(date,datetime)): return value.isoformat()
    if isinstance(value,Decimal): return str(value)
    if isinstance(value,float): return value if math.isfinite(value) else None
    if hasattr(value,"item"): return _safe(value.item())
    if isinstance(value,Mapping): return {str(k):_safe(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [_safe(v) for v in value]
    return str(value)


def _canonical_code(value):
    text=str(value).strip().split(".")[0]
    if text.endswith(".0"): text=text[:-2]
    if not text.isdigit(): raise ValueError(f"invalid ChinaClear stock code: {value!r}")
    base=text.zfill(6)
    if base.startswith("920"): exchange="BJ"
    elif base.startswith("6"): exchange="SH"
    elif base.startswith(("0","3")): exchange="SZ"
    elif base.startswith(("4","8")): exchange="BJ"
    else: raise ValueError(f"unsupported non-A-share code in ChinaClear pledge file: {value!r}")
    return security_code(base,exchange)


def _parse_chinaclear_export(content):
    """Read the header row from the public export, including title spacer rows."""
    import pandas as pd
    preview = pd.read_excel(BytesIO(content), header=None, nrows=6)
    candidates = [i for i, row in preview.iterrows()
                  if {"统计日期", "证券代码"}.issubset({str(v).strip() for v in row})]
    if len(candidates) != 1:
        raise ValueError("ChinaClear export has missing or ambiguous header")
    frame = pd.read_excel(BytesIO(content), header=candidates[0], dtype={"证券代码": str})
    frame.columns = [str(c).strip() for c in frame.columns]
    frame = frame.rename(columns={
        "证券代码":"股票代码", "证券简称":"股票简称", "质押笔数(笔)":"质押笔数",
        "无限售股份质押数量(万)":"无限售股份质押数量", "有限售股份质押数量(万)":"有限售股份质押数量",
        "A股总股本(万)":"A股总股本", "质押比例（%）":"质押比例",
    })
    required = ["统计日期","股票代码","股票简称","质押笔数","无限售股份质押数量",
                "有限售股份质押数量","A股总股本","质押比例"]
    if not set(required).issubset(frame.columns):
        raise ValueError("ChinaClear export has missing columns")
    frame = frame.loc[frame["股票代码"].notna(), required].copy()
    frame["统计日期"] = pd.to_datetime(frame["统计日期"].astype(str), format="%Y%m%d", errors="raise").dt.date
    for col in required[3:]:
        frame[col] = pd.to_numeric(frame[col], errors="raise")
    return frame


def _fetch_chinaclear_export(day):
    query = urlencode({"queryDate":day.strftime("%Y.%m.%d"), "type":"proportion"})
    request = Request("https://biz.chinaclear.cn/gpzy/exportStockPledgeInfoFile?" + query, headers={
        "User-Agent":"Mozilla/5.0", "Referer":"https://biz.chinaclear.cn/gpzy/helloGpzy",
        "Origin":"https://biz.chinaclear.cn",
    })
    with urlopen(request, timeout=20) as response:
        content = response.read(16 * 1024 * 1024 + 1)
    if len(content) > 16 * 1024 * 1024:
        raise ValueError("ChinaClear export exceeds 16 MiB")
    return _parse_chinaclear_export(content)


def fetch_chinaclear_pledge_rows(api,query_dates,*,max_rows_per_date=10000):
    if not callable(getattr(api,"stock_gpzy_pledge_ratio_chinaclear",None)):
        raise RuntimeError("installed AKShare must expose stock_gpzy_pledge_ratio_chinaclear (AKShare >= 1.20.81)")
    if isinstance(max_rows_per_date,bool) or not isinstance(max_rows_per_date,int) or max_rows_per_date<1:
        raise ValueError("max_rows_per_date must be positive")
    dates=tuple(sorted({_day(x) for x in query_dates}))
    if not dates: raise ValueError("query_dates must be non-empty")
    if dates[0]<_EARLIEST: raise ValueError("ChinaClear pledge data starts on 2018-03-09")
    output=[]
    for day in dates:
        text=day.strftime("%Y%m%d")
        try:
            frame=api.stock_gpzy_pledge_ratio_chinaclear(date=text)
        except Exception as exc:
            # Some AKShare versions read the spacer row as the header.
            if (isinstance(exc, KeyError) and exc.args == ("股票代码",)
                and getattr(api.stock_gpzy_pledge_ratio_chinaclear, "__module__", "").startswith("akshare.")):
                frame = _fetch_chinaclear_export(day)
            elif type(exc).__name__=="InvalidParameterError":
                output.append({
                    "record_type":"query_status","query_date":day.isoformat(),
                    "status":"no_data","source_record_id":f"chinaclear-pledge-no-data:{text}",
                    "source_endpoint":"stock_gpzy_pledge_ratio_chinaclear",
                    "upstream_provider":"chinaclear",
                })
                continue
            else:
                raise
        if frame is None or getattr(frame,"empty",False):
            output.append({
                "record_type":"query_status","query_date":day.isoformat(),
                "status":"no_data","source_record_id":f"chinaclear-pledge-no-data:{text}",
                "source_endpoint":"stock_gpzy_pledge_ratio_chinaclear",
                "upstream_provider":"chinaclear",
            })
            continue
        rows=frame.to_dict(orient="records") if hasattr(frame,"to_dict") else list(frame)
        if len(rows)>max_rows_per_date:
            raise ValueError(f"ChinaClear pledge rows exceed limit for {text}")
        seen=set()
        for row in rows:
            code=_canonical_code(row["股票代码"])
            observation=_day(row["统计日期"])
            if observation!=day:
                raise ValueError(f"ChinaClear observation date mismatch for {code}: {observation} != {day}")
            if code in seen: raise ValueError(f"duplicate ChinaClear pledge row for {code} on {day}")
            seen.add(code)
            safe=_safe(row)
            digest=hashlib.sha256(
                json.dumps({"date":text,"code":code,"payload":safe},sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
            ).hexdigest()
            output.append({
                "record_type":"pledge_ratio","security_code":code,
                "observation_date":day.isoformat(),"query_date":day.isoformat(),
                "source_record_id":f"chinaclear-pledge:{digest}",
                "source_endpoint":"stock_gpzy_pledge_ratio_chinaclear",
                "upstream_provider":"chinaclear","source_payload":safe,
            })
    return output


class ChinaClearPledgeCollector(BaseCollector):
    source_id="chinaclear"
    dataset_name="shareholder_pledge_raw"
    def __init__(self,api=None): self.api=api
    def collect(self,request:CollectionRequest):
        if request.source_id!=self.source_id or request.dataset_name!=self.dataset_name:
            raise ValueError("request does not match ChinaClear pledge collector")
        api=self.api
        if api is None:
            import akshare as api
        return fetch_chinaclear_pledge_rows(
            api,request.parameters.get("query_dates",[]),
            max_rows_per_date=request.parameters.get("max_rows_per_date",10000),
        )
