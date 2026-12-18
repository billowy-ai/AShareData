# Index constituent snapshot reconciliation

This tool audits already-published NORMALIZED `index_constituent_snapshots` Parquet files. It does not collect data and does not infer historical membership validity intervals.

## Run a local reconciliation

Pass one Parquet file per source. Each file may contain multiple indices and snapshot dates.

```bash
PYTHONPATH=src python scripts/reconcile_index_constituent_snapshots.py \
  --input baostock=data/normalized/index_constituent_snapshots/baostock.parquet \
  --input tqcenter=data/normalized/index_constituent_snapshots/tqcenter.parquet \
  --output data/derived/index_constituent_reconciliation/report.json
```

The JSON report contains:

- `snapshot_comparisons`: exact-date membership comparison, per-source member counts, missing sources, union/intersection and symmetric differences.
- `coverage`: one row per source/index/snapshot date, member count, weighted member count and source-reported update dates.
- `temporal_changes`: observed additions/removals between adjacent snapshots from the same source and index, with a configurable large-change threshold.
- `counts`: report-level totals for matched, mismatched, coverage-gap and single-source snapshot groups.

## Optional DERIVED publication

To register the report and its parent manifest lineage, keep the output inside `data-root` and provide all publication arguments:

```bash
PYTHONPATH=src python scripts/reconcile_index_constituent_snapshots.py \
  --input baostock=...parquet \
  --input tqcenter=...parquet \
  --output data/derived/index_constituent_reconciliation/report.json \
  --data-root data \
  --manifest-root manifests \
  --catalog-path catalog.duckdb \
  --parent-manifest RAW_OR_NORMALIZED_PARENT_MANIFEST_ID \
  --run-id index-constituent-reconcile-20261219
```

Use one or more actual input manifest IDs as parents. The tool does not invent lineage IDs.

## Interpretation constraints

- Comparisons are only between snapshots with the exact same `index_code` and `snapshot_date`. A source absent for that date is a coverage gap.
- A membership mismatch is a discrepancy requiring review; it is not automatically evidence that one provider is wrong. Provider refresh times may differ.
- `snapshot_date` is the query/snapshot date, not an effective membership date. `source_update_date` is provider metadata, not an effective date.
- The tool never derives `valid_from` / `valid_to` from snapshots and never emits historical membership intervals.
- Provider-native weights are retained but not compared across providers. Cross-source weight comparison is enabled only when both sides declare the same explicit non-native unit.
- A large temporal change is a review flag, not a hard data-quality failure.
- Coverage describes only the supplied files. It is not a claim of complete market-wide or all-history coverage.

## Source limitations

- BaoStock historical constituents are currently supported only for the indices explicitly mapped by its adapter.
- AKShare's current constituent endpoint is current-snapshot-only and cannot backfill history.
- TQCenter's native client still requires validation in the configured Windows environment; Linux tests cover only the injected callable contract.
