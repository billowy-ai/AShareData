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
