# Security Master Development Progress

Last updated: 2026-12-18

## Scope

Implement the security master as a bounded, source-adaptable pipeline. The GitHub CI
environment validates code and mocked responses; it does not perform bulk market-data
collection. TQCenter remains an injected/offline adapter in CI because it is a Windows
desktop application.

## Progress

| Item | Status | Evidence / remaining work |
|---|---|---|
| Canonical security code and exchange validation | Done | `security_code()`; explicit SH/SZ/BJ suffix required |
| Common security-master normalization | Done | `normalize_security()`, nullable lifecycle dates and timezone-aware collection time |
| AKShare response mapping | Done (unit-level) | `map_akshare_rows()`; explicit source-column map |
| TQCenter response mapping | Done (offline) | `map_tqcenter_record()`; no terminal/network connection in CI |
| Bounded collector contract | Done | Injected single-security fetch callback; request restricted to 1–10 codes |
| NORMALIZED Parquet publication | Done | Security pipeline and quality validation |
| Manifest, SHA-256 and DuckDB catalog registration | Done | Integration test verifies manifest round-trip and catalog lookup |
| AKShare per-symbol fetch adapter | Implemented; CI pending | Uses `stock_individual_info_em(symbol=...)`, never a market-wide list endpoint |
| AKShare real endpoint verification | Not yet verified | Run a separately approved, one-symbol smoke test; validate current endpoint response keys and listing-date availability |
| TQCenter live verification | Deferred | Requires the user's Windows TQCenter environment; do not run in GitHub Actions |

## Bounded AKShare interface

`fetch_akshare_security("600000.SH")` makes one symbol-level request and returns the
source fields `代码`, `名称`, `上市时间`, and `行业`. It imports AKShare lazily,
requires an explicit exchange suffix, and rejects an empty or mismatched response.
The caller can pass this function as `fetch_one` to `SecurityMasterCollector`.

The collector itself caps requests at 10 securities. No bulk listing endpoint is used
by this adapter. A successful mocked test proves the request contract and mapping
logic only; it does not prove that the upstream endpoint is currently reachable or
that all fields are populated.

## Latest commits and CI

- Adapter implementation: `ee06f5bd097d122395959e8c4f886fef270d067e`
- Adapter tests: `06472659281022a3e2b63171adc85972543e458a`
- At the time of this update, the focused `Test security master` run #8 and
  `A1.7 collection framework tests` run #15 were queued. Do not mark this change
  CI-passed until their final conclusions are successful.

## Next acceptance steps

1. Confirm the focused unit/integration CI runs pass.
2. Execute a one-symbol AKShare smoke test outside the normal CI path, with no
   market-wide download and no persisted bulk dataset.
3. Record the actual returned field names, response shape, timestamp and result.
4. Feed the one-symbol result through normalization, quality validation, Parquet
   publication and manifest/catalog registration.
5. Keep TQCenter adapter tests offline; arrange a separate Windows validation when
   the desktop environment is available.
