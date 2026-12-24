"""Conservative normalization of AKShare shareholder and market activity observations."""
from __future__ import annotations
import hashlib, json
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo
from .security_master import security_code
from .schema import arrow_schema_for, load_registry

KINDS={"top10_holder","free_top10_holder","restricted_release","block_trade"}
ALIASES={
 "shareholder_name":("股东名称","股东名称-股东名称","股东"),
 "shares_qty":("持股数量","持股总数","本次变动数量","解禁数量","成交股数"),
 "holding_ratio":("持股比例","占总股本比例","占流通股比例"),
 "price_amount":("成交均价","成交价格","交易均价"),
 "amount":("成交金额","成交总额"),
}
def _date(v, field):
 if v is None or str(v).strip() in {"","--","nan","NaT","None"}: return None
 if isinstance(v,datetime): return v.date()
 if type(v) is date: return v
 s=str(v).strip()
 if len(s)==8 and s.isdigit(): s=f"{s[:4]}-{s[4:6]}-{s[6:]}"
 try: return date.fromisoformat(s[:10])
 except ValueError as e: raise ValueError(f"invalid {field}: {v!r}") from e
def _num(v, field):
 if v is None or str(v).strip() in {"","--","nan","None","<NA>"}: return None
 try: x=Decimal(str(v).strip().replace(",","").replace("%",""))
 except (InvalidOperation,ValueError) as e: raise ValueError(f"invalid {field}") from e
 if not x.is_finite(): raise ValueError(f"{field} must be finite")
 return x
def _pick(p, field):
 return next((p[k] for k in ALIASES[field] if k in p),None)

def normalize_akshare_market_activity(raw_rows:Sequence[Mapping[str,Any]],*,collected_at:datetime,max_rows:int=200000):
 if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone-aware")
 if isinstance(max_rows,bool) or not isinstance(max_rows,int) or max_rows<1: raise ValueError("max_rows must be positive")
 if len(raw_rows)>max_rows: raise ValueError("shareholder activity batch exceeds max_rows")
 out=[]; seen=set(); tz=ZoneInfo("Asia/Shanghai")
 for i,r in enumerate(raw_rows):
  kind=r.get("record_type")
  if kind not in KINDS: raise ValueError(f"unsupported activity type at row {i}: {kind!r}")
  code=r.get("security_code")
  if not isinstance(code,str) or "." not in code: raise ValueError(f"invalid security_code at row {i}")
  base,ex=code.rsplit(".",1); code=security_code(base,ex)
  p=r.get("source_payload")
  if not isinstance(p,Mapping): raise ValueError(f"source_payload required at row {i}")
  rid=str(r.get("source_record_id","")).strip()
  if not rid: raise ValueError(f"source_record_id required at row {i}")
  period=_date(r.get("report_period"),"report_period")
  announcement=_date(r.get("announcement_date"),"announcement_date")
  effective=_date(r.get("effective_date"),"effective_date")
  if kind in {"top10_holder","free_top10_holder"} and period is None: raise ValueError("holder snapshot requires report_period")
  if kind in {"restricted_release","block_trade"} and effective is None: raise ValueError(f"{kind} requires effective_date")
  available=None
  if announcement:
   available=datetime.combine(announcement,time(23,59,59),tzinfo=tz).astimezone(timezone.utc)
   if available>collected_at.astimezone(timezone.utc): raise ValueError("announcement_date is later than collected_at")
  shares=_num(_pick(p,"shares_qty"),"shares_qty"); ratio=_num(_pick(p,"holding_ratio"),"holding_ratio")
  price=_num(_pick(p,"price_amount"),"price_amount"); amount=_num(_pick(p,"amount"),"amount")
  if shares is not None and shares<0: raise ValueError("shares_qty cannot be negative")
  if ratio is not None:
   ratio_key=next((k for k in ALIASES["holding_ratio"] if k in p),None)
   if ratio_key and "%" in str(p[ratio_key]): ratio/=Decimal(100)
   if not Decimal(0)<=ratio<=Decimal(1): raise ValueError("holding_ratio must be in [0,1]")
  if (price is not None and price<0) or (amount is not None and amount<0): raise ValueError("price and amount cannot be negative")
  identity=f"{kind}|{code}|{rid}"
  if identity in seen: raise ValueError(f"duplicate activity identity: {identity}")
  seen.add(identity)
  payload=json.dumps(dict(p),ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str)
  out.append({"activity_id":hashlib.sha256(identity.encode()).hexdigest(),"activity_type":kind,
   "security_code":code,"report_period":period,"announcement_date":announcement,"effective_date":effective,
   "available_at":available,"shareholder_name":_pick(p,"shareholder_name"),"shares_qty":shares,
   "holding_ratio":ratio,"price_amount":price,"amount":amount,"source":r.get("source_id") or "akshare",
   "source_record_id":rid,"revision_id":hashlib.sha256(payload.encode()).hexdigest(),
   "source_payload_json":payload,"collected_at":collected_at.astimezone(timezone.utc)})
 if not out: raise ValueError("shareholder activity batch is empty")
 return sorted(out,key=lambda x:(x["effective_date"] or x["report_period"] or date.min,x["security_code"],x["activity_id"]))

def build_akshare_market_activity_table(raw_rows,*,registry_path,validator,run_id,collected_at=None,max_rows=200000):
 import pyarrow as pa
 rows=normalize_akshare_market_activity(raw_rows,collected_at=collected_at or datetime.now(timezone.utc),max_rows=max_rows)
 table=pa.Table.from_pylist(rows,schema=arrow_schema_for(load_registry(registry_path),"shareholder_market_activity"))
 report=validator.validate_table("shareholder_market_activity",table,run_id=run_id)
 if not report.passed: raise ValueError("shareholder market activity quality validation failed")
 return table,report

def publish_akshare_market_activity_dataset(table,*,data_root,manifest_root,catalog,run_id,schema_registry_path,code_version,quality_report,raw_manifest_id):
 from pathlib import Path
 from .dataset_pipeline import publish_dataset
 dates=[d for d in table["effective_date"].to_pylist()+table["report_period"].to_pylist() if d is not None]
 if not dates: raise ValueError("shareholder activity publication has no dated observations")
 return publish_dataset(table,dataset_name="shareholder_market_activity",
  path=Path(data_root)/"normalized"/"shareholders"/"market_activity"/f"{run_id}.parquet",
  data_root=data_root,manifest_root=manifest_root,catalog=catalog,source_id="akshare",run_id=run_id,
  dataset_version="1.0.0",schema_registry_path=schema_registry_path,code_version=code_version,
  quality_report=quality_report,parent_manifest_ids=(raw_manifest_id,),min_date=min(dates),max_date=max(dates),
  parameters={"raw_payload_retained":True,"announcement_available_at_policy":"announcement_date_end_of_day_asia_shanghai",
   "missing_announcement_date":"available_at_null_not_pit_usable","unknown_fields":"preserved_not_inferred",
   "source_is_eastmoney_backed":True})
