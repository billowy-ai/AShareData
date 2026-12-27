"""Coverage, lineage and conflict audit for shareholder market activity."""
from __future__ import annotations
from collections import Counter,defaultdict
from datetime import date
from typing import Mapping,Sequence

_COMPARE=("shares_qty","holding_ratio","price_amount","amount","change_type")
def audit_shareholder_market_activity(rows:Sequence[Mapping],*,expected_security_codes=(),
 expected_activity_types=(),expected_dates=(),upstream_by_source=None):
 """Audit explicit expected universe; never infer completeness from observed rows."""
 upstream_by_source=dict(upstream_by_source or {})
 seen_ids=set();duplicates=[];source_counts=Counter();pit_missing=0
 observed=set();groups=defaultdict(list);unknown_sources=set()
 for i,row in enumerate(rows):
  for field in ("activity_id","activity_type","security_code","source","source_record_id"):
   if not row.get(field):raise ValueError(f"row {i} missing {field}")
  identity=row["activity_id"]
  if identity in seen_ids:duplicates.append(identity)
  seen_ids.add(identity);source_counts[row["source"]]+=1
  if row.get("available_at") is None:pit_missing+=1
  day=row.get("report_period") if row["activity_type"] in {"top10_holder","free_top10_holder"} else row.get("effective_date")
  if day is not None:
   observed.add((row["security_code"],row["activity_type"],day))
   key=(row["security_code"],row["activity_type"],day,row.get("shareholder_name"))
   groups[key].append(row)
  provider=row.get("upstream_provider") or upstream_by_source.get(row["source"])
  if not provider:unknown_sources.add(row["source"])
  else:upstream_by_source.setdefault(row["source"],provider)
 conflicts=[];non_independent=[]
 for key,items in groups.items():
  if len(items)<2:continue
  providers={x.get("upstream_provider") or upstream_by_source.get(x["source"]) for x in items}
  providers.discard(None)
  if len(providers)<2:
   non_independent.append({"business_key":[str(x) for x in key],"sources":sorted({x["source"] for x in items}),"upstream_providers":sorted(providers)})
   continue
  values={tuple(str(x.get(f)) for f in _COMPARE) for x in items}
  if len(values)>1:
   conflicts.append({"business_key":[str(x) for x in key],"sources":sorted({x["source"] for x in items}),
    "values":[{f:(str(x.get(f)) if x.get(f) is not None else None) for f in _COMPARE} for x in items]})
 expected=set()
 for code in expected_security_codes:
  for kind in expected_activity_types:
   for day in expected_dates:expected.add((code,kind,day))
 missing=sorted(expected-observed,key=lambda x:(x[0],x[1],x[2]))
 return {"row_count":len(rows),"source_counts":dict(sorted(source_counts.items())),
  "expected_grid_size":len(expected),"observed_grid_size":len(expected&observed) if expected else len(observed),
  "missing_expected_keys":[{"security_code":x[0],"activity_type":x[1],"date":str(x[2])} for x in missing],
  "coverage_ratio":(len(expected&observed)/len(expected)) if expected else None,
  "coverage_complete":bool(expected) and not missing,"coverage_claimed":False,
  "pit_unavailable_rows":pit_missing,"duplicate_activity_ids":sorted(set(duplicates)),
  "cross_source_conflicts":conflicts,"non_independent_source_overlaps":non_independent,
  "sources_without_upstream_lineage":sorted(unknown_sources)}
