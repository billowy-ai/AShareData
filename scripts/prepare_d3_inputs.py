#!/usr/bin/env python3
from __future__ import annotations
import argparse, gzip, hashlib, json, os
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
import akshare as ak
import baostock as bs
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/d3"
ST=ROOT/"data/st/normalized/daily_status.csv.gz"
QUALITY=ROOT/"data/st/quality_report.json"
TZ=ZoneInfo("Asia/Shanghai")
NOTICE="https://news.spdb.com.cn/investor_relation/company_report/202407/P020240710607607691605.pdf"

def frame(rs):
    if rs.error_code!="0": raise RuntimeError(f"BaoStock: {rs.error_code} {rs.error_msg}")
    rows=[]
    while rs.next(): rows.append(rs.get_row_data())
    return pd.DataFrame(rows,columns=rs.fields)

def d(value):
    if value is None or pd.isna(value) or str(value).strip() in {"","-","--","nan"}: return None
    x=pd.to_datetime(value,errors="coerce")
    if pd.isna(x): raise ValueError(f"invalid date: {value!r}")
    return x.date()

def ratio(value):
    if value is None or pd.isna(value) or str(value).strip() in {"","-","--","nan"}: return Decimal("0")
    x=Decimal(str(value))/Decimal("10")
    if not x.is_finite() or x<0: raise ValueError("invalid CNINFO per-ten-share ratio")
    return x

def write(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(payload,encoding="utf-8")
    os.replace(tmp,path)

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--symbol",default="600000.SH")
    p.add_argument("--start-date",default="2024-07-01")
    p.add_argument("--end-date",default="2024-07-31")
    a=p.parse_args()
    symbol=a.symbol.upper()
    if symbol!="600000.SH": raise ValueError("initial D3 acceptance is pinned to 600000.SH")
    start,end=date.fromisoformat(a.start_date),date.fromisoformat(a.end_date)
    if start>end or (end-start).days+1>31: raise ValueError("maximum window is 31 calendar days")
    if not ST.is_file() or not json.loads(QUALITY.read_text())["passed"]: raise RuntimeError("ST archive is missing or failed quality checks")
    lg=bs.login()
    if lg.error_code!="0": raise RuntimeError(f"BaoStock login failed: {lg.error_msg}")
    try:
        basic=frame(bs.query_stock_basic(code="sh.600000"))
        if len(basic)!=1 or str(basic.iloc[0]["type"])!="1": raise RuntimeError("BaoStock stock-basic lookup failed")
        cal=frame(bs.query_trade_dates(start_date=start.isoformat(),end_date=end.isoformat()))
        sessions=sorted(d(x) for x in cal.loc[cal.is_trading_day.astype(str)=="1","calendar_date"])
        hist=frame(bs.query_history_k_data_plus("sh.600000","date,code,isST,tradestatus",start_date=start.isoformat(),end_date=end.isoformat(),frequency="d",adjustflag="3"))
    finally:
        bs.logout()
    sina=ak.tool_trade_date_hist_sina()
    sina_days={d(x) for x in sina.trade_date if start<=d(x)<=end}
    if set(sessions)!=sina_days: raise RuntimeError("BaoStock and AKShare Sina calendars disagree")
    hist["trade_date"]=pd.to_datetime(hist.date,errors="raise").dt.date
    hist=hist[hist.trade_date.isin(sessions)].copy()
    if hist.trade_date.duplicated().any() or set(hist.trade_date)!=set(sessions): raise RuntimeError("BaoStock daily status does not cover every calendar session")
    archived=pd.read_csv(ST,compression="gzip",dtype=str).fillna("")
    archived=archived[(archived.code=="sh.600000") & archived.trade_date.between(start.isoformat(),end.isoformat())]
    old=dict(zip(archived.trade_date,archived.is_st))
    if len(old)!=len(archived) or any(old.get(x.isoformat()) not in {"0","1"} or old[x.isoformat()]!=str(r.isST) for x,r in hist.set_index("trade_date").iterrows()):
        raise RuntimeError("live and archived BaoStock isST values do not match")
    basic_row=basic.iloc[0]
    rows=[]
    for r in hist.sort_values("trade_date").to_dict("records"):
        day=r["trade_date"]
        rows.append({"symbol":symbol,"board":"main","is_st":str(r["isST"]),"ipo_date":basic_row.ipoDate,
          "ipo_no_limit_sessions":0,"tick_size":"0.01","buy_lot":100,"sell_lot":1,"active":"true",
          "valid_from":day.isoformat(),"valid_to":day.isoformat(),"announcement_date":day.isoformat(),
          "revision":1,"suspended":"true" if str(r["tradestatus"])=="0" else "false","security_name":basic_row.code_name})
    df=ak.stock_dividend_cninfo(symbol="600000")
    required={"实施方案公告日期","送股比例","转增比例","派息比例","股权登记日","除权日","派息日","股份到账日"}
    if not required.issubset(df.columns): raise RuntimeError(f"CNINFO columns missing: {sorted(required-set(df.columns))}")
    events=[]
    for r in df.to_dict("records"):
        ex=d(r["除权日"])
        if ex is None or not start<=ex<=end: continue
        ann=d(r["实施方案公告日期"])
        if ann is None: raise RuntimeError("implemented event has no announcement date")
        cash,bonus,transfer=ratio(r["派息比例"]),ratio(r["送股比例"]),ratio(r["转增比例"])
        typ="mixed" if cash and (bonus or transfer) else "cash_dividend" if cash else "bonus" if bonus else "transfer" if transfer else "other"
        raw=json.dumps({k:(None if pd.isna(v) else str(v)) for k,v in r.items()},ensure_ascii=False,sort_keys=True,separators=(",",":"))
        fp=hashlib.sha256(raw.encode()).hexdigest()
        identity=f"akshare_cninfo|{symbol}|{ex.isoformat()}|{ann.isoformat()}"
        eid=hashlib.sha256(identity.encode()).hexdigest()[:32]
        known=datetime.combine(ann,time(23,59,59),tzinfo=TZ).isoformat()
        events.append({"event_id":"akshare-cninfo-"+eid,"symbol":symbol,"action_type":typ,
          "announcement_at":known,"knowledge_at":known,"effective_date":ex.isoformat(),"source":"akshare_cninfo",
          "source_revision":1,"source_payload_fingerprint":fp,"status":"confirmed",
          "record_date":d(r["股权登记日"]).isoformat() if d(r["股权登记日"]) else None,
          "ex_date":ex.isoformat(),"payment_date":d(r["派息日"]).isoformat() if d(r["派息日"]) else None,
          "listing_date":d(r["股份到账日"]).isoformat() if d(r["股份到账日"]) else None,
          "cash_dividend_per_share":str(cash),"bonus_ratio":str(bonus),"transfer_ratio":str(transfer),
          "adjustment_price_multiplier":None,"adjustment_volume_multiplier":None})
    if len(events)!=1 or events[0]["ex_date"]!="2024-07-18" or events[0]["record_date"]!="2024-07-17" or Decimal(events[0]["cash_dividend_per_share"])!=Decimal("0.321"):
        raise RuntimeError(f"CNINFO did not return the expected 2024 SPDB implemented distribution: {events}")
    OUT.mkdir(parents=True,exist_ok=True)
    calpath=OUT/"trading-calendar.csv"; secpath=OUT/"security-master.csv"; evpath=OUT/"corporate-action-events.json"
    pd.DataFrame({"trade_date":[x.isoformat() for x in sessions]}).to_csv(calpath,index=False)
    pd.DataFrame(rows).to_csv(secpath,index=False)
    write(evpath,json.dumps({"schema_version":1,"events":events},ensure_ascii=False,indent=2)+"\n")
    policy={"schema_version":1,"policy_version":"d3-bounded-single-provider-2026-12-17","priority_direction":"higher_wins","sources":{}}
    for name,reason,evidence in [
      ("akshare","Sole market-bar provider in this bounded run; no cross-provider ranking is asserted.","AKShare stock_zh_a_hist_em raw bars."),
      ("akshare_cninfo","Sole corporate-action provider in this bounded run; CNINFO row hash is retained.",NOTICE),
      ("tqcenter","Not used in this live run; equal priority avoids claiming an untested source ranking.","AShare TQCenter offline contract tests; Windows-native connection not tested.")]:
        policy["sources"][name]={"priority":0,"backfill_allowed":False,"provider_revision_required":False,"rationale":reason,"evidence_ref":evidence}
    polpath=OUT/"source-priority-policy.json"; write(polpath,json.dumps(policy,ensure_ascii=False,indent=2)+"\n")
    cfgpath=OUT/"data.akshare.yaml"
    write(cfgpath,f'''provider:\n  name: akshare\n  source_priority: 0\nsync:\n  period: 1d\n  start_date: "{start:%Y%m%d}"\n  end_date: "{end:%Y%m%d}"\n  symbols: ["{symbol}"]\n  output_dir: data/raw/akshare-d3\n  batch_size: 500\n  date_chunk_days: 31\n  calendar_path: data/d3/trading-calendar.csv\n  source_priority_policy_path: data/d3/source-priority-policy.json\n''')
    files=[calpath,secpath,evpath,polpath,cfgpath]
    manifest={"schema_version":1,"generated_at":datetime.now(TZ).isoformat(),"symbol":symbol,
      "start_date":start.isoformat(),"end_date":end.isoformat(),"calendar_sessions":len(sessions),
      "security_master_rows":len(rows),"corporate_action_count":len(events),
      "calendar_sources":["BaoStock query_trade_dates","AKShare tool_trade_date_hist_sina"],
      "security_sources":["BaoStock query_stock_basic","BaoStock query_history_k_data_plus isST/tradestatus","AShareData historical ST archive"],
      "corporate_action_source":"AKShare stock_dividend_cninfo / CNINFO","issuer_notice":NOTICE,
      "pit_knowledge_cutoff":"2024-07-09T23:59:59+08:00","current_knowledge_cutoff":"2026-12-17T23:59:59+08:00",
      "as_of_date":"2024-07-31","as_of_at":"2026-12-17T23:59:59+08:00",
      "limitations":["one security only; not full-market coverage","calendar is cross-checked third-party data, not an exchange-issued calendar certification",
       "daily ST is effective-date history; original announcement timestamps are not reconstructed",
       "CNINFO date-only announcement is conservatively mapped to 23:59:59 Asia/Shanghai","TQCenter Windows-native connectivity not tested"],
      "files":{x.name:{"sha256":sha(x),"bytes":x.stat().st_size} for x in files}}
    write(OUT/"manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"output":str(OUT),"sessions":len(sessions),"security_rows":len(rows),"events":events,"files":manifest["files"]},ensure_ascii=False,indent=2))
if __name__=="__main__": main()
