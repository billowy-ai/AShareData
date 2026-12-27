#!/usr/bin/env python3
"""Build TQCenter-first preferred industry_daily DERIVED dataset."""
from __future__ import annotations
import argparse,json,os
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.collection.industry import select_preferred_industry_daily
from ashare_data.dataset_pipeline import build_dataset_table,publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator

ROOT=Path(__file__).resolve().parents[1]
PRIORITY=("tqcenter","akshare")


def _mapping(value,label):
    if "=" not in value: raise ValueError(f"{label} must use source=value")
    source,item=value.split("=",1)
    if source not in PRIORITY or not item: raise ValueError(f"{label} source must be one of {PRIORITY}")
    return source,item


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",action="append",required=True,metavar="SOURCE=PARQUET")
    p.add_argument("--parent-manifest",action="append",required=True,metavar="SOURCE=MANIFEST_ID")
    p.add_argument("--run-id",required=True)
    p.add_argument("--data-root",type=Path,default=ROOT/"data")
    p.add_argument("--manifest-root",type=Path,default=ROOT/"metadata"/"manifests")
    p.add_argument("--catalog-path",type=Path,default=ROOT/"metadata"/"catalog.duckdb")
    p.add_argument("--code-version",default=os.environ.get("GITHUB_SHA","local"))
    a=p.parse_args()
    inputs=dict(_mapping(x,"--input") for x in a.input)
    parents=dict(_mapping(x,"--parent-manifest") for x in a.parent_manifest)
    if len(inputs)!=len(a.input) or len(parents)!=len(a.parent_manifest):
        raise SystemExit("duplicate source supplied")
    if set(inputs)!=set(parents): raise SystemExit("each source input needs exactly one parent manifest")
    source_rows={}
    for source,path in inputs.items():
        file=Path(path)
        if not file.is_file(): raise SystemExit(f"industry Parquet does not exist: {file}")
        source_rows[source]=pq.read_table(file).to_pylist()
    rows=select_preferred_industry_daily(source_rows,priority=PRIORITY)
    schema=ROOT/"configs"/"schemas"/"registry.yaml"
    validator=QualityValidator(schema,ROOT/"configs"/"quality"/"rules.yaml")
    table,report=build_dataset_table(
        rows,dataset_name="industry_daily_preferred",registry_path=schema,
        validator=validator,run_id=a.run_id,
    )
    conflicts=sum(x["reconciliation_status"]=="conflict" for x in rows)
    supplemented=sum(x["reconciliation_status"]=="supplemented" for x in rows)
    with MetadataCatalog(a.catalog_path) as catalog:
        registered={x["manifest_id"]:x for x in catalog.list_manifests("industry_daily")}
        for source,mid in parents.items():
            parent=registered.get(mid)
            if parent is None: raise ValueError(f"parent is not registered industry_daily: {mid}")
            if parent["source_id"]!=source or parent["quality_status"]!="passed":
                raise ValueError(f"parent source/quality mismatch for {source}: {mid}")
        manifest,manifest_path=publish_dataset(
            table,dataset_name="industry_daily_preferred",
            path=a.data_root/"derived"/"market"/"industry_daily_preferred"/f"{a.run_id}.parquet",
            data_root=a.data_root,manifest_root=a.manifest_root,catalog=catalog,
            source_id=None,run_id=a.run_id,dataset_version="1.0.0",
            schema_registry_path=schema,code_version=a.code_version,
            quality_report=report,
            parent_manifest_ids=tuple(parents[x] for x in PRIORITY if x in parents),
            min_date=min(x["trade_date"] for x in rows),
            max_date=max(x["trade_date"] for x in rows),
            parameters={
                "selection_policy":">".join(PRIORITY),
                "input_sources":[x for x in PRIORITY if x in source_rows],
                "input_manifest_ids":parents,
                "conflict_rows":conflicts,"supplemented_rows":supplemented,
                "conflicts_are_retained":True,
            },
        )
    print(json.dumps({
        "status":"completed","dataset":"industry_daily_preferred",
        "row_count":table.num_rows,"conflict_rows":conflicts,
        "supplemented_rows":supplemented,"selection_policy":">".join(PRIORITY),
        "manifest_id":manifest.manifest_id,"manifest_path":str(manifest_path),
        "quality_passed":report.passed,
    },ensure_ascii=False,indent=2))


if __name__=="__main__": main()
