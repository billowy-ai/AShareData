# D07 index, industry and board membership completion notes

## Implemented contracts

D07 is the index/industry/board domain; D08 is shareholder and capital behavior.
The repository already contains adapters and base pipelines for index master and daily bars, index constituent snapshots, industry master/daily bars, taxonomy-versioned industry membership snapshots, concept master/member snapshots, source-evidenced effective membership intervals, and snapshot-only observations.

## This batch's hardening

- Legacy industry interval normalization now requires an explicit classification version.
- Overlap validation is scoped to classification system + version + member. A member cannot be simultaneously assigned to two industries in the same taxonomy version, while different taxonomy versions and classification systems remain independent.
- Industry intervals carry announcement_date, available_at and pit_usable. If only an announcement date is known, available_at uses the Shanghai end-of-day convention. Missing publication evidence remains non-PIT-usable.
- Index constituent reconciliation accepts an explicit expected index/date grid and reports groups missing from every source, exact missing keys and snapshot coverage ratio. The expected grid is user-declared, never inferred from provider rows.
- Empty source input is representable when that source is part of the declared comparison universe.
- The D05 CNINFO plan validator reports tampered deterministic request identity before secondary date-bound errors, fixing the single failing test in the preceding D05/D06 CI batch.

## Expected-grid audit

~~~bash
PYTHONPATH=src python scripts/reconcile_index_constituent_snapshots.py \
  --input baostock=data/normalized/index_constituent_snapshots/baostock.parquet \
  --input tqcenter=data/normalized/index_constituent_snapshots/tqcenter.parquet \
  --expected-index-codes 000300.SH 000905.SH 000852.SH \
  --expected-snapshot-dates 2026-06-30 2026-09-30 2026-12-31 \
  --output data/reports/index-constituent-reconciliation.json
~~~

Both expected-grid arguments are required together. Without them, the report is an observed-input comparison and cannot claim missing groups that were never declared expected.

## Acceptance boundary

- AKShare index constituent API is current-snapshot-only; it is not a historical backfill source.
- BaoStock history is limited to explicitly mapped indices. Unsupported indices fail explicitly.
- TQCenter native Windows callable and historical coverage require local validation.
- Industry and concept current snapshots are not business-effective intervals. Only source-supported valid_from/valid_to evidence can populate effective membership.
- Historical taxonomy versions, full-market history and BSE coverage remain unverified until source evidence is collected and reviewed.
- CI fixtures validate contracts, not provider coverage or official effective dates.
