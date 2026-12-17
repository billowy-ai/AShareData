# AShareData

A-share public data collection repository. The first dataset is ST / delisting lifecycle data.

## ST dataset

- Output directory: `data/st/`
- Historical daily ST status: BaoStock daily K-line field `isST`
- Current ST snapshot: AKShare `stock_zh_a_st_em`
- Delisted security master: BaoStock `query_stock_basic` (`status=0`, `outDate`)
- Exchange / delisted-board supplementary snapshots: AKShare delisting interfaces when available
- Tushare is optional and is not required by the free-only collection path.

See [data/st/README.md](data/st/README.md) and [docs/st-data.md](docs/st-data.md).

## Quick start

Python 3.10+:

```bash
python -m pip install -r requirements.txt
python scripts/collect_st_data.py --start-date 1990-01-01
```

The collector writes raw provider snapshots and normalized CSV/CSV.GZ files under `data/st/`.
It uses public/free interfaces; availability, historical depth, and completeness are measured at collection time rather than assumed.

## Important

- Current ST membership is not backfilled into historical dates.
- Blank or unavailable historical `isST` values remain unknown; they are not converted to `false`.
- BaoStock's security universe and historical coverage must be checked against exchange records. The dataset must not be described as complete until coverage validation passes.
- Exchange announcements are retained as a separate event-verification workstream; current ST snapshots do not establish historical ST effective dates.
