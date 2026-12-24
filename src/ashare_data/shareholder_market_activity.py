"""Conservative normalization and publication for shareholder market activity.

Unknown provider fields and ambiguous units stay in the immutable source payload.
This module deliberately does not infer that AKShare and Eastmoney are independent.
"""
from __future__ import annotations
import hashlib, json
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo
import pyarrow as pa
from .schema import arrow_schema_for, load_registry
from .security_master import security_code

KINDS={"top10_holder","free_top10_holder","restricted_release","block_trade"}
ALIASES={
 "shareholder_name":("股东名称","股东名称-股东名称","股东"),
 "shareholder_type":("股东类型","股东性质"),
 "change_type":("变动类型","持股变动"),
 "shares_qty":("持股数量","持股数量(股)","持股数量（股）","本次变动数量","解禁数量","成交股数"),
 "holding_ratio":("持股比例","占总股本比例","占流通股比例"),
 "price_amount":("成交均价","成交价格","交易均价"),
 "amount":("成交金额","成交总额"),
}
def _date(v,field):
 if v is None or str(v).strip() in {"","--","nan","NaT","None"}: return None
 if isinstance(v,datetime): return v.date()
 if type(v) is date: return v
 s=str(v).strip()
 if len(s)==8 and s.isdigit(): s=f"{s[:4]}-{s[4:6]}-{s[6:]}"
 try:return date.fromisoformat(s[:10])
 except ValueError as e:raise ValueError(f"invalid {field}: {v!r}") from e
def _decimal(v,field):
 if v is None or str(v).strip() in {"","--","nan","None","<NA>"}:return None
 try:x=Decimal(str(v).strip().replace(",","").replace("%",""))
 except (InvalidOperation,ValueError) as e:raise ValueError(f"invalid {field}: {v!r}") from e
 if not x.is_finite():raise ValueError(f"{field} must be finite")
 return x
def _pick(p,field):
 return next(((k,p[k]) for k in ALIASES[field] if k in p), (None,None))
def normalize_akshare_market_activity(raw_rows:Sequence[Mapping[str,Any]],*,collected_at:datetime,max_rows:int=200000):
 if collected_at.tzinfo is None or collected_at.utcoffset() is None:raise ValueError("collected_at must be timezone-aware")
 if isinstance(max_rows,bool) or not isinstance(max_rows,int) or max_rows<1:raise ValueError("max_rows must be positive")
 if len(raw_rows)>max_rows:raise ValueError("shareholder activity batch exceeds max_rows")
 out=[];seen=set();tz=ZoneInfo("Asia/Shanghai")
 for i,r in enumerate(raw_rows):
  kind=r.get("record_type")
  if kind not in KINDS:raise ValueError(f"unsupported activity type at row {i}: {kind!r}")
  raw_code=r.get("security_code")
  if not isinstance(raw_code,str) or "." not in raw_code:raise ValueError(f"invalid security_code at row {i}")
  base,exchange=raw_code.rsplit(".",1);code=security_code(base,exchange)
  payload=r.get("source_payload")
  if not isinstance(payload,Mapping):raise ValueError(f"source_payload required at row {i}")
  rid=str(r.get("source_record_id","")).strip()
  if not rid:raise ValueError(f"source_record_id required at row {i}")
  period=_date(r.get("report_period"),"report_period")
  announcement=_date(r.get("announcement_date"),"announcement_date")
  effective=_date(r.get("effective_date"),"effective_date")
  if kind in {"top10_holder","free_top10_holder"} and period is None:raise ValueError("holder snapshot requires report_period")
  if kind in {"restricted_release","block_trade"} and effective is None:raise ValueError(f"{kind} requires effective_date")
  available=None
  if announcement is not None:
   available=datetime.combine(announcement,time(23,59,59),tzinfo=tz).astimezone(timezone.utc)
   if available>collected_at.astimezone(timezone.utc):raise ValueError("announcement_date is later than collected_at")
  shareholder_name,_=_pick(payload,"shareholder_name")
  shareholder_type,_=_pick(payload,"shareholder_type")
  change_type,_=_pick(payload,"change_type")
  shares_key,shares_raw=_pick(payload,"shares_qty")
  ratio_key,ratio_raw=_pick(payload,"holding_ratio")
  price_key,price_raw=_pick(payload,"price_amount")
  amount_key,amount_raw=_pick(payload,"amount")
  shares=_decimal(shares_raw,"shares_qty");ratio=_decimal(ratio_raw,"holding_ratio")
  price=_decimal(price_raw,"price_amount");amount=_decimal(amount_raw,"amount")
  if shares is not None and shares<0:raise ValueError("shares_qty cannot be negative")
  if ratio is not None:
   if ratio_key and "%" in str(ratio_raw):ratio/=Decimal(100)
   if not Decimal(0)<=ratio<=Decimal(1):raise ValueError("holding_ratio must be in [0,1]")
  if (price is not None and price<0) or (amount is not None and amount<0):raise ValueError("price and amount cannot be negative")
  # Units are recorded, not guessed or converted without explicit source labels.
  shares_unit=("share" if shares_key in {"持股数量(股)","持股数量（股）","成交股数","解禁数量"} else "provider_native") if shares is not None else None
  price_unit="CNY/share" if price is not None else None
  amount_unit="provider_native" if amount is not None else None
  identity=f"{kind}|{code}|{rid}"
  if identity in seen:raise ValueError(f"duplicate activity identity: {identity}")
  seen.add(identity)
  payload_json=json.dumps(dict(payload),ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str)
  out.append({"activity_id":hashlib.sha256(identity.encode()).hexdigest(),"activity_type":kind,
   "security_code":code,"report_period":period,"announcement_date":announcement,
   "effective_date":effective,"available_at":available,"shareholder_name":shareholder_name,
   "shareholder_type":shareholder_type,"change_type":change_type,"shares_qty":shares,
   "shares_unit":shares_unit,"holding_ratio":ratio,"price_amount":price,"price_unit":price_unit,
   "amount":amount,"amount_unit":amount_unit,"source":str(r.get("source_id") or "akshare"),
   "source_endpoint":r.get("source_endpoint"),"upstream_provider":r.get("upstream_provider") or "eastmoney",
   "source_record_id":rid,"revision_id":hashlib.sha256(payload_json.encode()).hexdigest(),
   "source_payload_json":payload_json,"collected_at":collected_at.astimezone(timezone.utc)})
 if not out:raise ValueError("shareholder activity batch is empty")
 return sorted(out,key=lambda x:(x["effective_date"] or x["report_period"] or date.min,x["security_code"],x["activity_id"]))
def build_akshare_market_activity_table(raw_rows,*,registry_path,validator,run_id,collected_at=None,max_rows=200000):
 rows=normalize_akshare_market_activity(raw_rows,collected_at=collected_at or datetime.now(timezone.utc),max_rows=max_rows)
 table=pa.Table.from_pylist(rows,schema=arrow_schema_for(load_registry(registry_path),"shareholder_market_activity"))
 report=validator.validate_table("shareholder_market_activity",table,run_id=run_id)
 if not report.passed:raise ValueError("shareholder market activity quality validation failed")
 return table,report
def publish_akshare_market_activity_dataset(table,*,data_root,manifest_root,catalog,run_id,schema_registry_path,code_version,quality_report,raw_manifest_id):
 from .dataset_pipeline import publish_dataset
 dates=[x for x in table["effective_date"].to_pylist()+table["report_period"].to_pylist() if x is not None]
 if not dates:raise ValueError("shareholder activity publication has no dated observations")
 return publish_dataset(table,dataset_name="shareholder_market_activity",
  path=Path(data_root)/"normalized"/"shareholders"/"market_activity"/f"{run_id}.parquet",
  data_root=data_root,manifest_root=manifest_root,catalog=catalog,source_id="akshare",run_id=run_id,
  dataset_version="1.0.0",schema_registry_path=schema_registry_path,code_version=code_version,
  quality_report=quality_report,parent_manifest_ids=(raw_manifest_id,),min_date=min(dates),max_date=max(dates),
  parameters={"raw_payload_retained":True,"announcement_available_at_policy":"announcement_date_end_of_day_asia_shanghai",
   "missing_announcement_date":"available_at_null_not_pit_usable","ambiguous_units":"provider_native_and_not_converted",
   "upstream_provider":"eastmoney"})
