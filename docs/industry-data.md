# Industry classification and index data

## Scope

D1.6 introduces two independent NORMALIZED datasets:

- `industry_master`: taxonomy nodes keyed by classification system, provider/version label and industry code.
- `industry_daily`: daily OHLC, volume and turnover for an industry index/board, keyed by taxonomy and date.

Industry taxonomies are never merged implicitly. For example, `eastmoney_industry`, `tqcenter_sw`, `sw`, `citics` and `csrc` are distinct classification systems. A provider's `provider_current` label identifies a current snapshot; it is not a historical taxonomy version.

## Current adapters

| Provider | Master | Industry daily | Constraint |
|---|---|---|---|
| AKShare | `stock_board_industry_name_em` | `stock_board_industry_hist_em` | Eastmoney industry-board taxonomy; current master snapshot only |
| TQCenter | Injected callable | Injected callable | Caller must provide field mapping, taxonomy/version and explicit volume/turnover units; native Windows verification remains separate |
| BaoStock | No complete industry taxonomy adapter in this milestone | No direct industry-index daily adapter | Its per-security industry classification is not an industry index time series; do not fabricate one by relabeling stock bars |

The AKShare industry daily adapter uses explicit date bounds and `adjust=""`. Its volume is converted from lots to shares; turnover is retained in CNY. TQCenter units must be supplied explicitly and are never guessed.

## Time semantics

- A current `industry_master` response is a point-in-time taxonomy snapshot, not a historical version.
- Current classification must not be backfilled into `industry_members.valid_from/valid_to`.
- Historical industry membership requires dated source evidence and is maintained separately in `industry_members`.
- `industry_daily.trade_date` is the market trading date, not the date the provider taxonomy became effective.

## Python usage

```python
from ashare_data.collection.industry import (
    akshare_industry_master_collector,
    akshare_industry_daily_collector,
)

master_collector = akshare_industry_master_collector()
# The collector returns provider-native RAW rows. Pass them through
# normalize_industry_master(...) before schema validation/publication.

# Build the name mapping from the selected master snapshot before requesting
# daily history. Never substitute a display name from a different taxonomy.
daily_collector = akshare_industry_daily_collector({
    "BK0475": "银行",
})
```

The current milestone provides adapters, normalizers, schema and quality contracts. Full RAW-to-NORMALIZED publication CLI, provider-specific BaoStock stock-to-industry mapping, official taxonomy reconciliation and bounded live verification remain open. Unit tests and CI do not count as real-data acceptance; track live evidence under RT-083 and RT-084 in `real-data-validation-plan.md`.

## Local publication CLI

The local entry point writes a provider-native RAW JSONL manifest, normalizes the selected dataset, validates its schema/quality rules, then publishes immutable Parquet with a NORMALIZED manifest and DuckDB lineage.

Example AKShare daily sample (one industry and a short date range):

```bash
PYTHONPATH=src python scripts/collect_industry_data.py \\
  --dataset industry_daily --source akshare \\
  --classification-system eastmoney_industry \\
  --classification-version provider_current \\
  --industry-codes BK0475 --industry-names '{"BK0475":"银行"}' \\
  --start-date 2026-12-01 --end-date 2026-12-10 \\
  --run-id industry-bank-20261201-20261210
```

For TQCenter, supply an importable callable and exact field mapping. The script disables automatic retries; rate-limited providers must not be hammered by unattended retry loops. It does not run from GitHub Actions automatically.


## D1.7 Historical industry membership

Membership is stored as change intervals where the source supplies actual business-effective dates. A provider that only returns its current constituents is stored as a dated snapshot; a comparison of snapshots does not prove the exact effective date of a membership change.

NORMALIZED datasets:

- `industry_member_snapshots`: one row per taxonomy/version, industry, security, snapshot date and source. It preserves source update date, availability time and collection time.
- `industry_members`: authoritative `[valid_from, valid_to)` intervals. Only records with source-supported effective dates belong here. The composite key includes taxonomy, taxonomy version, industry, member, start date and source.
- `industry_membership_observations` (DERIVED): first-observed intervals derived from snapshots. They are explicitly labeled `snapshot_only`; they are not valid-time intervals and are excluded from PIT membership queries.

Time fields are intentionally distinct:

- `valid_from` / `valid_to`: business-effective interval, half-open `[valid_from, valid_to)`.
- `snapshot_date`: date represented by a provider snapshot.
- `source_update_date`: provider-supplied update date, when available.
- `available_at`: earliest known time the information was available to the research system.
- `collected_at`: time this system collected the record.

The helper module `ashare_data.collection.industry_members` provides snapshot normalization, source-explicit effective interval normalization, snapshot observation reconciliation, and PIT queries. PIT queries filter by taxonomy/version, industry, effective interval and optional knowledge cutoff. Snapshot-only observations are never returned as historical effective membership. Overlapping intervals for the same member are rejected as ambiguous rather than silently choosing a source.

### Current source capability

- AKShare `stock_board_industry_cons_em` supplies a current Eastmoney constituent list. The adapter is a current snapshot collector; it does not provide historical effective intervals.
- TQCenter is supported through an injected callable with explicit member-code field mapping. Native Windows validation remains outstanding.
- BaoStock has not been promoted to an industry-membership history source. Its security-to-industry fields must be independently verified before adding a provider adapter.

The local entry point `scripts/collect_industry_members.py` publishes bounded member snapshots through RAW JSONL/Manifest and NORMALIZED Parquet/Manifest with DuckDB lineage. Example:

```bash
PYTHONPATH=src python scripts/collect_industry_members.py \\
  --source akshare --classification-system eastmoney_industry \\
  --classification-version provider_current --snapshot-date 2026-12-18 \\
  --industry-codes BK0475 --industry-names '{"BK0475":"银行"}' \\
  --run-id industry-members-bank-20261218 --max-rows 10000
```

For TQCenter, pass an importable callable and exact member-code field with `--tqcenter-callable` and `--member-code-column`. Member codes are normalized to the project's `NNNNNN.EXCHANGE` format. The snapshot collector does not run in automatic CI. Historical interval completeness and source correctness remain open under RT-085/RT-086; offline tests do not constitute live data acceptance.


## D1.8 Concept-board membership

Concept boards use a separate taxonomy namespace from industry classifications. The initial Eastmoney namespace is `eastmoney_concept`; the current provider snapshot version is explicitly labeled `provider_current` and must not be represented as a historical taxonomy revision.

NORMALIZED datasets:
- `concept_master`: taxonomy/version-scoped concept code and name observations, retaining source identity.
- `concept_member_snapshots`: selected concept constituents at a requested snapshot date, retaining source update date, availability and collection timestamps.
- `concept_members`: source-evidenced business-effective intervals only, using half-open `[valid_from, valid_to)`.
- `concept_membership_observations` (DERIVED): differences across dated snapshots, always labeled `snapshot_only`; excluded from effective PIT queries.

The `ashare_data.collection.concepts` module provides concept master/member normalization, conservative snapshot reconciliation, source-evidenced interval normalization and PIT queries with an optional knowledge cutoff. It rejects duplicate members, invalid intervals, unknown exchange prefixes and ambiguous overlapping effective intervals. Snapshot observations never populate `valid_from/valid_to`.

AKShare candidates are `stock_board_concept_name_em()` and `stock_board_concept_cons_em(symbol=...)`. These are treated as current master/current member endpoints only. No historical effective dates are inferred. TQCenter support is provider-neutral through the bounded injected collector; native Windows client mapping remains unverified. BaoStock is not claimed as a concept-history source.

The D1.8 code foundation is intentionally separate from D1.7 industry data. The bounded local entry point `scripts/collect_concept_members.py` publishes provider-native RAW JSONL/Manifest and NORMALIZED Parquet/Manifest with DuckDB lineage. AKShare is restricted to the current Asia/Shanghai snapshot date; no historical backdating is allowed. Live interface verification and historical coverage remain open under RT-087–RT-090.


## Preferred industry daily and coverage audit

The normalized `industry_daily` source datasets remain immutable and source-specific. The DERIVED `industry_daily_preferred` layer applies TQCenter-first, then AKShare field selection; conflicts are retained in `conflicts_json` and never silently overwritten. Both sources must be normalized to shares/CNY before comparison. The AKShare adapter explicitly converts lot volume to shares; TQCenter callers must supply the correct source units.

Build preferred data:

```bash
python scripts/build_preferred_industry_daily.py \
  --input akshare=data/normalized/industry_daily/<akshare-run-id>.parquet \
  --parent-manifest akshare=<industry-daily-manifest-id> \
  --run-id industry-preferred-run
```

Coverage requires an index/industry validity range JSON keyed by taxonomy, taxonomy version and industry code, plus a complete calendar baseline:

```bash
python scripts/reconcile_industry_daily.py \
  --industry-daily-parquet data/derived/market/industry_daily_preferred/industry-preferred-run.parquet \
  --calendar-parquet data/normalized/market/trade_calendar/calendar.parquet \
  --calendar-coverage-json data/reports/calendar-coverage.json \
  --industry-ranges-json data/reports/industry-ranges.json \
  --output data/reports/industry-daily-coverage.json
```

The Eastmoney current taxonomy is not retroactively applied to historical periods. Range dates must come from dated taxonomy evidence; otherwise mark the range unverified rather than inventing historical validity.
