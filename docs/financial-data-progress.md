# D06 financial statements and PIT facts

## Existing collection and publication flow

D06 uses source-specific RAW collectors and explicit field maps:

| Source | Entry point | Scope / limitation |
|---|---|---|
| TQCenter | `scripts/collect_tqcenter_financial_facts.py` | Primary source; up to 10 securities per request; explicit FN field map required |
| AKShare/Sina | `scripts/collect_akshare_financial_facts.py` | Supplementary; SH/SZ only; explicit statement-column mapping required |
| BaoStock | `scripts/collect_baostock_financial_facts.py` | Supplementary quarterly APIs; SH/SZ only; explicit field mapping required |

Each source preserves its own RAW payload, source identity, source record ID,
revision ID, collection timestamp and normalized `financial_facts` Manifest.
Provider values are not silently unit-converted. Zero values are preserved;
empty-value semantics remain provider-specific and must be mapped explicitly.

The field-map examples under `configs/{tqcenter,akshare,baostock}/` are
intentionally placeholders. Copy the relevant example to a separately reviewed
local YAML file and replace every placeholder before running the commands below.
They must not be used for production until metric semantics, statement type,
consolidation scope, unit and currency have been verified against the actual
provider field dictionary. In particular, TQCenter FN codes are not guessed by
this project.

## Batch collection and resume

The batch runner supports all three sources and deterministic checkpoints.
TQCenter defaults to 10 securities per batch (and rejects a larger batch);
AKShare and BaoStock default to 50.

TQCenter example:

```bash
python scripts/collect_financial_facts_batch.py \
  --source tqcenter \
  --security-codes-file examples/security-universe.txt \
  --fields FN1,FN96 --field-map configs/tqcenter/financial-field-map.yaml \
  --start-date 2010-01-01 --end-date 2026-12-31 \
  --run-id-prefix financial-tq --checkpoint data/checkpoints/financial-tq.json
```

AKShare example:

```bash
python scripts/collect_financial_facts_batch.py \
  --source akshare --statement income \
  --security-codes-file examples/security-universe.txt \
  --fields 归母净利润 --field-map configs/akshare/financial-field-map.yaml \
  --start-date 2010-01-01 --end-date 2026-12-31 \
  --run-id-prefix financial-ak --checkpoint data/checkpoints/financial-ak.json
```

BaoStock example:

```bash
python scripts/collect_financial_facts_batch.py \
  --source baostock --statement-method query_profit_data \
  --security-codes-file examples/security-universe.txt \
  --fields netProfit,epsTTM --field-map configs/baostock/financial-field-map.yaml \
  --start-date 2010-01-01 --end-date 2026-12-31 \
  --run-id-prefix financial-bs --checkpoint data/checkpoints/financial-bs.json
```

Use `--resume` with the same arguments and checkpoint after interruption.
The request fingerprint includes the security universe, field-map content,
source, dates, fields, batch size, runtime paths and code version. A changed
request requires a new checkpoint. A source response with no rows is recorded
as an observation, not as proof that the security has no financial history.

## Point-in-time semantics

Canonical facts distinguish:

- `report_period`: financial period end;
- `announcement_date`: public disclosure date;
- `available_at`: PIT availability timestamp;
- `revision_id`: one immutable source revision;
- `collected_at`: local collection time.

Current source mappers use the end of the announcement date in
Asia/Shanghai as `available_at` (23:59:59 local time). This is a conservative
date-level visibility convention, not the original intraday disclosure time.
Do not treat it as an exact publication timestamp.

`financial_facts_as_of()` selects the latest known revision for each
security/period/statement/metric. For cross-source preferred selection, use
`reconcile_financial_facts_as_of()`: it selects the latest revision within
each source, then applies TQCenter > AKShare > BaoStock priority. A null
preferred value may be supplemented by a lower-priority source. Different
values, units or currencies are retained as explicit conflicts.

## PIT audit and reconciliation

Combine source Parquet or JSONL inputs:

```bash
python scripts/audit_financial_facts.py \
  --input data/normalized/financial_facts/tqcenter/<file>.parquet \
  --input data/normalized/financial_facts/akshare/<file>.parquet \
  --input data/normalized/financial_facts/baostock/<file>.parquet \
  --as-of 2026-12-31T23:59:59+08:00 \
  --expected-security-codes-file examples/security-universe.txt \
  --output reports/financial-pit-audit.json \
  --selected-output reports/financial-facts-preferred.jsonl
```

The audit checks required dimensions, revision uniqueness, PIT timestamp
ordering, source coverage and cross-source conflicts. Missing expected
securities are unknown, not zero-valued or financially inactive. The report
always keeps `coverage_complete=false`: complete coverage requires an explicit
expected metric/period universe and verified provider history, which cannot be
inferred from a non-empty file.

## Current acceptance boundary

- Offline adapters, mappers, schema validation, publication and fixture tests
  can be validated in CI without Windows.
- TQCenter FN field semantics and units require the user's local field
  dictionary and Windows sample.
- AKShare and BaoStock historical coverage, restatement behavior and units
  require live sample verification.
- BSE coverage is not established for the AKShare/BaoStock statement adapters.
- No live provider coverage or full-market financial completeness is claimed
  by the offline audit.
