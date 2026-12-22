# Local TQCenter capabilities

The local Windows client can be probed with the phase 3 profile after initializing
the configured TQCenter environment. The profile contains explicit requests for
security lists, sector catalogs and selected membership snapshots, stock and market
statistics, share capital, ex-day data, limit status, and ETF and convertible-bond
examples. It does not collect private watchlists or positions.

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

The stock-master collection path uses `get_stock_list(market="5", list_type=1)`
for discovery. The TQCenter API reference identifies market `5` as all A-shares
and `list_type=1` as code/name records. It deliberately does not query the
separate ETF, fund, convertible-bond, REITs, index, futures, HK or US categories.

Run the complete stock-universe path on the Windows TQCenter host with:

```powershell
python scripts/collect_security_master.py --all-a-shares --run-id tq-all-a-shares-YYYYMMDD
```

The discovered universe is first stored as its own immutable RAW manifest. The
codes are then sent to `get_stock_info_batch` in bounded groups of ten, and each
detail batch is normalized and linked to its RAW manifest. Ten is the current
project batch size, not a claim about the vendor's maximum supported batch size.

The market-5 list is a current discovery snapshot, not a complete historical
security lifecycle. A stock missing from a later snapshot is not automatically
marked delisted, and the current list must not be used to reconstruct past
listing/unlisting dates. Historical delisted-stock coverage remains a separate
lifecycle reconciliation task. The actual Windows API response shape, full
market coverage and client-local data availability still require live evidence.
