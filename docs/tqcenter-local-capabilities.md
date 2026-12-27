# Local TQCenter capabilities

The local Windows client can be probed with the phase 3 profile after initializing
the configured TQCenter environment. The profile contains explicit requests for
security lists, sector catalogs and selected membership snapshots, stock and market
statistics, share capital, ex-day data and limit status. Earlier probe profiles may
contain ETF/convertible-bond examples for interface reconnaissance; those are not
part of the current product collection scope. It does not collect private watchlists
or positions.

```powershell
python scripts/tqcenter_evidence_collector.py --plan configs/tqcenter/evidence-phase-3-local.json --output .\evidence --zip
```

The codes used for sector membership were selected from the observed catalog.
Verify them against the current catalog before refreshing the profile. Membership
and limit-status results are current snapshots. They cannot establish historical
membership or status. The profile contains sample field codes, and the units and
historical coverage still require validation.

`fetch_tqcenter_statistics` preserves each `Value` array and its date. It requires
explicit metric codes because an empty field list may return null. A missing
sector response raises an error. A successful API invocation alone does not
establish data completeness. The adapter does not publish normalized datasets or
infer metric units.


## Statistics call signatures

The local Phase 3 capability profile records these positional call shapes, which
the collector follows:

- `get_gpjy_value(stock_list, field_list, start_time, end_time)`
- `get_bkjy_value(stock_list, field_list, start_time, end_time)`
- `get_scjy_value(field_list, start_time, end_time)`

The GP/BK/SC field arrays are retained as provider-native values. These signatures
are based on the local probe plan and still require confirmation against the
installed Windows client before live acceptance.


## A-share stock universe discovery

The former single-category `market="5"` discovery note is obsolete.
The current stock-universe path uses the explicit SH/SZ and BSE categories
documented below: `market="50"` plus `market="53"`.


## A-share stock universe discovery

The stock-master collection path discovers mainland A-share stocks from two
TQCenter categories: `get_stock_list(market="50", list_type=1)` for Shanghai
and Shenzhen A-shares, and `get_stock_list(market="53", list_type=1)` for
Beijing Stock Exchange A-shares. The separate ETF, fund, bond, REITs, index,
futures, HK and US categories are deliberately excluded.

Run the complete stock-universe path on the Windows TQCenter host with:

```powershell
python scripts/collect_security_master.py --all-a-shares --run-id tq-all-a-shares-YYYYMMDD
```

The discovered universe is first stored as its own immutable RAW manifest. The
codes are then sent to `get_stock_info_batch` in bounded groups of ten, and each
detail batch is normalized and linked to its RAW manifest. Ten is the current
project batch size, not a claim about the vendor's maximum supported batch size.

The two category lists are validated against their expected exchange suffixes
(SH/SZ for market 50, BJ for market 53); duplicates and empty responses fail
closed. The snapshots are current discovery results, not a complete historical
security lifecycle. A stock missing from a later snapshot is not automatically
marked delisted, and current lists must not reconstruct past listing/unlisting
dates. Historical delisted-stock coverage remains a separate lifecycle
reconciliation task. Actual Windows response shape and local data coverage still
require live evidence.


## Listing and delisting lifecycle field mapping

- TQCenter `get_stock_info_batch`: `J_start` is mapped to an explicit
  `listing` lifecycle event. `IsQuitGP` is a current delisting-period flag;
  it is not a delisting date and must not create a `delisting` event.
- BaoStock `query_stock_basic`: only `type=1` stock rows are eligible.
  `ipoDate` maps to `listing`; `outDate` maps to `delisting`.
  `status=0` without `outDate` remains date-unknown and must not generate a
  fabricated event.
- These adapters create source-specific event facts using the shared
  `security_lifecycle_events` contract. They do not create daily security-master
  snapshots, and they do not infer last-trade dates, termination dates or reasons.
- BaoStock's published API contract documents `ipoDate`, `outDate`, `type`
  and `status`; historical coverage and the completeness of the current dataset
  still require local reconciliation. Windows TQCenter live responses remain
  unverified until captured by the local evidence collector.


## Lifecycle event collection pipeline

Run after a TQCenter security-master collection has completed:

    python scripts/collect_security_lifecycle.py --tqcenter-snapshot-id tq-all-a-shares-YYYYMMDD --run-id lifecycle-YYYYMMDD

The command reuses matching raw_security_master batch manifests; it does not
initialize or call the Windows TQCenter client. BaoStock query_stock_basic and
AKShare SSE/SZSE delisting lists are collected through CollectionEngine into
immutable RAW JSONL manifests. NORMALIZED security_lifecycle_events Parquet is
published with quality evidence and lineage to all input RAW manifests.

AKShare's SSE list includes non-A-share rows (including B shares); the normalized
adapter accepts only six-digit SH A-share codes beginning with 6 and SZ A-share
codes beginning with 0 or 3. The current SSE endpoint exposes a 暂停上市日期
field rather than a confirmed termination date, so it contributes only the
explicit listing date; that pause date is not mislabelled as delisting. The SZ
collector requests the terminated-listing category, not the suspended-listing
category. AKShare does not currently provide
a verified BSE delisting list in this pipeline. Native rows remain in RAW even
when excluded from the A-share normalized event set.

Cross-source date disagreements are retained as separate source observations
and summarized in manifest parameters. No provider is silently selected as
the winner. The command fails closed if any selected source returns an empty
or malformed result, if the normalized event set is empty, or if quality
validation fails. BaoStock/AKShare live coverage is not considered validated
until the command is run locally and reconciled against known delisted stocks.
