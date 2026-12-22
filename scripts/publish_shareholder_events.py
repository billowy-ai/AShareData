#!/usr/bin/env python3
"""Publish manually approved shareholder events bound to source evidence Manifests."""
from __future__ import annotations
import argparse,json,os
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.metadata import MetadataCatalog,read_manifest
from ashare_data.metadata.source_registry import load_source_registry
from ashare_data.quality.validator import QualityValidator
from ashare_data.shareholder_pipeline import build_shareholder_events_table,publish_shareholder_events_dataset

ROOT=Path(__file__).resolve().parents[1]


def _load_approved(path):
    text=path.read_text(encoding="utf-8")
    try: payload=json.loads(text)
    except json.JSONDecodeError: return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(payload,dict):
        events=payload.get("approved_events",payload.get("normalized_events"))
        if not isinstance(events,list): raise ValueError("JSON package requires approved_events or normalized_events")
        return events
    if isinstance(payload,list): return payload
    raise ValueError("approved input must be JSONL, JSON array, or review package")


def _load_parents(catalog,dataset,data_root,raw_root,manifest_ids):
    registered={x["manifest_id"]:x for x in catalog.list_manifests(dataset)}
    evidence={}
    for mid in manifest_ids:
        item=registered.get(mid)
        if item is None: raise ValueError(f"parent manifest not registered under {dataset}: {mid}")
        source=item.get("source_id")
        if not source: raise ValueError(f"parent manifest has no source_id: {mid}")
        manifest=read_manifest(Path(item["manifest_path"]))
        root=raw_root if manifest.layer=="RAW" else data_root
        rows=evidence.setdefault(source,[])
        for file in catalog.list_files(mid):
            path=root/file["file_path"]
            if not path.is_file(): raise FileNotFoundError(path)
            if path.suffix.lower()==".parquet": rows.extend(pq.read_table(path).to_pylist())
            elif path.suffix.lower() in {".jsonl",".ndjson"}:
                rows.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            else: raise ValueError(f"unsupported parent evidence file: {path}")
    return evidence


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--parent-dataset",required=True)
    p.add_argument("--parent-manifest",action="append",required=True)
    p.add_argument("--run-id",required=True)
    p.add_argument("--data-root",type=Path,default=ROOT/"data")
    p.add_argument("--raw-root",type=Path,default=ROOT/"data"/"raw")
    p.add_argument("--manifest-root",type=Path,default=ROOT/"metadata"/"manifests")
    p.add_argument("--catalog-path",type=Path,default=ROOT/"metadata"/"catalog.duckdb")
    p.add_argument("--max-rows",type=int,default=100000)
    p.add_argument("--code-version",default=os.environ.get("GITHUB_SHA","local"))
    a=p.parse_args()
    approved=_load_approved(a.input)
    if a.max_rows<1 or len(approved)>a.max_rows: raise SystemExit("invalid --max-rows or oversized input")
    registry=ROOT/"configs"/"sources"/"registry.yaml"
    schema=ROOT/"configs"/"schemas"/"registry.yaml"
    with MetadataCatalog(a.catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(registry))
        evidence=_load_parents(catalog,a.parent_dataset,a.data_root,a.raw_root,a.parent_manifest)
        validator=QualityValidator(schema,ROOT/"configs"/"quality"/"rules.yaml")
        table,report,bound=build_shareholder_events_table(
            approved,evidence_rows_by_source=evidence,registry_path=schema,
            validator=validator,run_id=a.run_id,max_rows=a.max_rows,
        )
        manifest,manifest_path=publish_shareholder_events_dataset(
            table,path=a.data_root/"normalized"/"events"/"shareholder_events"/f"{a.run_id}.parquet",
            data_root=a.data_root,manifest_root=a.manifest_root,catalog=catalog,
            run_id=a.run_id,schema_registry_path=schema,code_version=a.code_version,
            quality_report=report,parent_manifest_ids=a.parent_manifest,
            parameters={"parent_dataset":a.parent_dataset,"approved_input":a.input.name,
                        "approved_event_count":len(bound),"source_ids":sorted(evidence)},
        )
    print(json.dumps({"status":"completed","dataset":"shareholder_events",
        "row_count":table.num_rows,"manifest_id":manifest.manifest_id,
        "manifest_path":str(manifest_path),"parent_manifest_ids":a.parent_manifest,
        "source_ids":sorted(evidence),"quality_passed":report.passed,
        "provider_coverage_claimed":False},ensure_ascii=False,indent=2))


if __name__=="__main__": main()
