"""Normalize ChinaClear weekly pledge-ratio snapshots without inventing PIT availability."""
from __future__ import annotations
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from typing import Any,Mapping,Sequence
import pyarrow as pa
from .schema import arrow_schema_for,load_registry


def _decimal(value:Any,field:str):
    if value is None or str(value).strip() in {"","nan","NaN","None","<NA>"}: return None
    try: result=Decimal(str(value).replace(",","").strip())
    except (InvalidOperation,TypeError,ValueError) as exc: raise ValueError(f"invalid ChinaClear {field}: {value!r}") from exc
    if not result.is_finite(): raise ValueError(f"non-finite ChinaClear {field}")
    return result


def normalize_chinaclear_pledge_rows(
    raw_rows:Sequence[Mapping[str,Any]],*,collected_at:datetime,
)->list[dict[str,Any]]:
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware")
    output=[]
    for i,raw in enumerate(raw_rows):
        if raw.get("record_type")!="pledge_ratio": continue
        payload=raw.get("source_payload")
        if not isinstance(payload,Mapping): raise ValueError(f"pledge RAW row {i} missing source_payload")
        code=raw.get("security_code")
        day=raw.get("observation_date")
        record_id=raw.get("source_record_id")
        if not all(isinstance(x,str) and x for x in (code,day,record_id)):
            raise ValueError(f"pledge RAW row {i} missing identity")
        count=_decimal(payload.get("质押笔数"),"pledge_count")
        if count is not None and (count<0 or count!=count.to_integral_value()):
            raise ValueError(f"invalid pledge_count for {code} {day}")
        free=_decimal(payload.get("无限售股份质押数量(万)",payload.get("无限售股份质押数量")),"free_pledged_shares")
        restricted=_decimal(payload.get("有限售股份质押数量(万)",payload.get("有限售股份质押数量")),"restricted_pledged_shares")
        capital=_decimal(payload.get("A股总股本(万)",payload.get("A股总股本")),"total_share_capital")
        ratio_pct=_decimal(payload.get("质押比例(%)",payload.get("质押比例")),"pledge_ratio")
        if ratio_pct is not None and not Decimal("0")<=ratio_pct<=Decimal("100"):
            raise ValueError(f"pledge ratio percent outside [0,100] for {code} {day}")
        output.append({
            "security_code":code,"observation_date":datetime.fromisoformat(day).date(),
            "pledge_count":int(count) if count is not None else None,
            "free_pledged_shares":free*Decimal("10000") if free is not None else None,
            "restricted_pledged_shares":restricted*Decimal("10000") if restricted is not None else None,
            "total_share_capital":capital*Decimal("10000") if capital is not None else None,
            "pledge_ratio":ratio_pct/Decimal("100") if ratio_pct is not None else None,
            "source":"chinaclear","source_record_id":record_id,
            "available_at":None,"pit_usable":False,"collected_at":collected_at,
        })
    if not output: raise ValueError("ChinaClear RAW batch contains no pledge-ratio rows")
    keys=[(x["security_code"],x["observation_date"]) for x in output]
    if len(keys)!=len(set(keys)): raise ValueError("duplicate ChinaClear pledge snapshot key")
    return sorted(output,key=lambda x:(x["observation_date"],x["security_code"]))


def build_chinaclear_pledge_table(raw_rows,*,registry_path,validator,run_id,collected_at=None):
    rows=normalize_chinaclear_pledge_rows(
        raw_rows,collected_at=collected_at or datetime.now(timezone.utc),
    )
    table=pa.Table.from_pylist(rows,schema=arrow_schema_for(load_registry(registry_path),"shareholder_pledge"))
    report=validator.validate_table("shareholder_pledge",table,run_id=run_id)
    if not report.passed: raise ValueError("ChinaClear pledge quality validation failed")
    return table,report


def publish_chinaclear_pledge_dataset(
    table,*,data_root,manifest_root,catalog,run_id,schema_registry_path,
    code_version,quality_report,raw_manifest_id,query_dates,missing_dates,
):
    from .dataset_pipeline import publish_dataset
    dates=table["observation_date"].to_pylist()
    return publish_dataset(
        table,dataset_name="shareholder_pledge",
        path=data_root/"normalized"/"shareholders"/"pledge"/f"{run_id}.parquet",
        data_root=data_root,manifest_root=manifest_root,catalog=catalog,
        source_id="chinaclear",run_id=run_id,dataset_version="1.0.0",
        schema_registry_path=schema_registry_path,code_version=code_version,
        quality_report=quality_report,parent_manifest_ids=(raw_manifest_id,),
        min_date=min(dates),max_date=max(dates),
        parameters={
            "cadence":"weekly_last_trading_day",
            "query_dates":list(query_dates),"missing_dates":list(missing_dates),
            "share_units_from_source":"10k_shares_converted_to_shares",
            "pledge_ratio_from_source":"percent_converted_to_fraction",
            "available_at_policy":"not_provided_by_source",
            "pit_usable":False,
        },
    )
