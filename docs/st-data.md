# ST / Delisting Data Source and Quality Plan

## Source decisions

| Dataset | Primary source | Supplement |
|---|---|---|
| Historical daily ST flag | BaoStock `query_history_k_data_plus(..., isST)` | Issuer / exchange announcements |
| Security master and IPO / delisting dates | BaoStock `query_stock_basic()` | SSE / SZSE official records |
| Current ST list | AKShare `stock_zh_a_st_em()` | TQCenter current `IsSTGP` in a future adapter |
| Delisted-board snapshot | AKShare `stock_zh_a_stop_em()` | Exchange public records |
| Exchange delisting lists | AKShare exchange interfaces, when available | SSE / SZSE official websites |
| ST effective / removal events | Not inferred in this phase | CNINFO and exchange announcements |

Tushare points and paid services are not required by this free-only baseline.

## BaoStock collection

1. Fetch the security master using `query_stock_basic()`.
2. Collect ordinary stocks (`type=1`).
3. Query each stock from max(requested start, IPO date) through min(requested end, outDate).
4. Read `date,code,isST` from daily K-line.
5. Preserve blank `isST` as unknown.
6. Cache each security and merge to `normalized/daily_status.csv.gz`.

References:
- [BaoStock Python API](https://github.com/baostock/baostock/blob/master/docs/pythonAPI.md)
- [BaoStock stock basic reference](https://www.baostock.com/mainContent?file=stockBasic.md)

## AKShare collection

The collector checks known function names at runtime because upstream interfaces can change:
- `stock_zh_a_st_em`: current ST list
- `stock_zh_a_stop_em`: delisted / special transfer-board snapshot
- `stock_info_sh_delist`: Shanghai delisting records
- `stock_info_sz_delist`: Shenzhen delisting records
- `stock_staq_net_stop`: legacy two-network/delisted-board endpoint

Raw provider responses are retained under `raw/akshare/`.

References:
- [AKShare stock documentation](https://akshare.akfamily.xyz/data/stock/stock.html)
- [AKShare changelog](https://github.com/akfamily/akshare/blob/main/docs/changelog.md)

## Validation gates

- Unique non-empty security codes in the security master.
- Unique (code, trade_date) daily-status keys.
- Dates within requested and IPO/delisting intervals.
- `is_st` values only 0, 1, or blank.
- Daily row counts and distinct securities by exchange and year.
- BaoStock delisted list compared with SSE/SZSE official lists.
- Historical ST rows sampled against dated issuer announcements.
- Current ST snapshot compared with TQCenter `IsSTGP` after a local TQCenter test.
- Missing periods, symbols, and fields reported explicitly.

## Known semantic limitations

- BaoStock `isST` does not distinguish ST from *ST or other risk-warning subtypes.
- `outDate` is not a delisting reason.
- Current ST list is point-in-time only.
- Exchange delisting lists do not establish daily ST history.
- Announcement publication date and effective date are distinct.
- A security can enter and exit ST multiple times; the daily history preserves each episode.
