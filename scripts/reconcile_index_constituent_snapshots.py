"""Reconcile normalized index constituent Parquet snapshots."""
from __future__ import annotations
import argparse, json
from datetime import date, datetime, timezone
from pathlib import Path
import pyarrow.parquet as pq
from ashare_data.index_constituent_reconciliation import reconcile_index_constituent_snapshots

def _parse_input(value):
    if "=" not in value: raise ValueError("each --input must use source_id=parquet_path")
    source, raw_path=value.split("=",1)
    if source not in {"baostock","akshare","tqcenter","tdx_f10"} or not raw_path: raise ValueError("unsupported source or empty path")
    return source,Path(raw_path)

def _publish(output,data_root,manifest_root,catalog_path,parents,run_id,code_version):
    from ashare_data.metadata import MetadataCatalog,build_manifest,file_record,write_manifest
    from ashare_data.metadata.source_registry import load_source_registry
    from ashare_data.schema import load_registry
    root,target=data_root.resolve(),output.resolve()
    try: target.relative_to(root)
    except ValueError as exc: raise ValueError("DERIVED report output must be located inside data_root") from exc
    report=json.loads(target.read_text(encoding="utf-8"))
    failed=bool(report["counts"]["mismatch"] or report["counts"]["coverage_gap"])
    base=Path(__file__).resolve().parents[1]
    version=load_registry(base/"configs/schemas/registry.yaml")["schema_registry_version"]
    manifest=build_manifest(dataset_name="index_constituent_reconciliation",dataset_version="1.0.0",layer="DERIVED",source_id=None,collected_at=datetime.now(timezone.utc),run_id=run_id,schema_registry_version=version,code_version=code_version,files=[file_record(target,root=root,row_count=report["counts"]["snapshot_groups"])],row_count=report["counts"]["snapshot_groups"],parent_manifest_ids=parents,parameters={"report_type":report["report_type"],"counts":report["counts"]},quality_status="failed" if failed else "passed")
    manifest_path=write_manifest(manifest,manifest_root)
    with MetadataCatalog(catalog_path) as catalog:
        catalog.register_source_registry(load_source_registry(base/"configs/sources/registry.yaml"))
        catalog.register_manifest(manifest,manifest_path=manifest_path)
        if not set(parents).issubset(set(catalog.lineage(manifest.manifest_id))): raise RuntimeError("failed to register all reconciliation lineage parents")
    return manifest.manifest_id

def main():
    p=argparse.ArgumentParser(description="Audit cross-source and temporal index constituent snapshots.")
    p.add_argument("--input",action="append",required=True,metavar="SOURCE=PARQUET")
    p.add_argument("--output",required=True); p.add_argument("--large-change-ratio",default="0.20")
    p.add_argument("--expected-index-codes",nargs="+",default=None)
    p.add_argument("--expected-snapshot-dates",nargs="+",default=None)
    p.add_argument("--data-root"); p.add_argument("--manifest-root"); p.add_argument("--catalog-path")
    p.add_argument("--parent-manifest",action="append",default=[]); p.add_argument("--run-id",default="index-constituent-reconciliation")
    p.add_argument("--code-version",default="working-tree"); a=p.parse_args()
    inputs=[_parse_input(x) for x in a.input]
    if len({s for s,_ in inputs})!=len(inputs): raise SystemExit("each source may be supplied only once")
    rows={}
    for source,path in inputs:
        if not path.is_file(): raise SystemExit(f"input Parquet does not exist: {path}")
        rows[source]=pq.read_table(path).to_pylist()
    if (a.expected_index_codes is None) != (a.expected_snapshot_dates is None):
        raise SystemExit("--expected-index-codes and --expected-snapshot-dates must be supplied together")
    expected_dates=[date.fromisoformat(value) for value in a.expected_snapshot_dates] if a.expected_snapshot_dates else None
    report=reconcile_index_constituent_snapshots(
        rows,large_change_ratio=a.large_change_ratio,
        expected_index_codes=a.expected_index_codes,expected_snapshot_dates=expected_dates,
    )
    output=Path(a.output); output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
    manifest_id=None; publication=(a.data_root,a.manifest_root,a.catalog_path)
    if any(publication):
        if not all(publication): raise SystemExit("--data-root, --manifest-root and --catalog-path must be supplied together")
        if not a.parent_manifest: raise SystemExit("DERIVED publication requires at least one --parent-manifest")
        manifest_id=_publish(output,Path(a.data_root),Path(a.manifest_root),Path(a.catalog_path),a.parent_manifest,a.run_id,a.code_version)
    print(json.dumps({"counts":report["counts"],"output":str(output.resolve()),"derived_manifest_id":manifest_id},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
