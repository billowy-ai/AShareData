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
