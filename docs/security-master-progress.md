# Security Master Development Progress

Last updated: 2026-12-18

## Scope

Implement the security master as a bounded, source-adaptable pipeline. Normal CI
validates code and mocked responses; it does not perform live or bulk market-data
collection. TQCenter remains an injected/offline adapter in CI because it is a
Windows desktop application.

## Progress

| Item | Status | Evidence / remaining work |
|---|---|---|
| Canonical security code and exchange validation | Done | \`security_code()\`; explicit SH/SZ/BJ suffix required |
| Common security-master normalization | Done | \`normalize_security()\`; nullable lifecycle dates and timezone-aware collection time |
| AKShare response mapping | Done (unit-level) | Explicit source-column map; live endpoint attempt failed upstream JSON parsing |
| TQCenter response mapping | Done (offline) | \`map_tqcenter_record()\`; no terminal/network connection in CI |
| BaoStock single-security adapter | Implemented | Calls \`query_stock_basic(code="sh.600000")\` style code-filtered API; never calls the no-argument full-market query |
| Bounded collector contract | Done | Explicit request scope; collector accepts 1..10 codes; smoke script passes exactly one |
| NORMALIZED Parquet publication | Done | Security pipeline and quality validation |
| Manifest, SHA-256 and DuckDB catalog registration | Done | Integration test verifies manifest round-trip and catalog lookup |
| AKShare live endpoint verification | Failed upstream | Run #1 for 600000.SH reached the adapter; Eastmoney response was not valid JSON; no rows were published |
| BaoStock live endpoint and full-pipeline verification | Pending | Manual/guarded workflow is configured to query exactly 600000.SH |
| TQCenter live verification | Deferred | Requires the user's Windows TQCenter environment; do not run in GitHub Actions |

## Strict collection boundary

- Live smoke tests are restricted to one explicit code. The accepted format is
  \`NNNNNN.SH\`, \`.SZ\` or \`.BJ\`.
- AKShare uses its per-symbol \`stock_individual_info_em(symbol=...)\` endpoint.
- BaoStock uses its code-filtered \`query_stock_basic(code=...)\` endpoint. The
  implementation does not call \`query_stock_basic()\` without a code.
- No all-market stock listing endpoint is called by either smoke test.
- Parquet, quality report, manifest and DuckDB catalog are written only to a
  temporary GitHub Actions runner directory. No data is committed or retained
  as a repository artifact.
- Normal unit-test CI remains mocked and offline. Mocked tests do not prove that
  a live upstream endpoint is available.
- The live workflow is guarded: manual dispatch supports choosing the source
  and one code; push-triggered live validation only runs for a commit message
  containing \`[run-akshare-one-symbol-smoke]\`.

## Next acceptance steps

1. Verify the BaoStock unit-test workflow passes.
2. Inspect the guarded BaoStock live run for exactly one requested code.
3. Confirm returned code/name/listing date/status, quality result, Parquet
   publication, manifest ID and DuckDB registration.
4. If BaoStock is unavailable from GitHub Actions, record that as an upstream
   or network limitation and defer live validation to a local environment;
   do not widen the query scope.
5. Keep TQCenter adapter tests offline; arrange separate Windows validation
   when the desktop environment is available.
