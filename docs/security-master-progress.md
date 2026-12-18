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
| Canonical security code and exchange validation | Done | `security_code()`; explicit SH/SZ/BJ suffix required |
| Common security-master normalization | Done | `normalize_security()`; nullable lifecycle dates and timezone-aware collection time |
| AKShare response mapping | Done (unit-level) | `map_akshare_rows()`; explicit source-column map |
| TQCenter response mapping | Done (offline) | `map_tqcenter_record()`; no terminal/network connection in CI |
| Bounded collector contract | Done | Injected single-security fetch callback; request restricted to 1–10 codes |
| NORMALIZED Parquet publication | Done | Security pipeline and quality validation |
| Manifest, SHA-256 and DuckDB catalog registration | Done | Integration test verifies manifest round-trip and catalog lookup |
| AKShare per-symbol fetch adapter | Implemented | Uses `stock_individual_info_em(symbol=...)`; no market-wide listing endpoint |
| AKShare live endpoint and full-pipeline verification | Manual workflow added; pending execution | Workflow accepts exactly one explicit security code, default `600000.SH`; fetches one record and validates normalization, quality, Parquet, Manifest and DuckDB registration |
| TQCenter live verification | Deferred | Requires the user's Windows TQCenter environment; do not run in GitHub Actions |

## Strict collection boundary

- The manual workflow is `workflow_dispatch` only; it does not run on push or pull request.
- Each run accepts exactly one code matching `NNNNNN.SH`, `.SZ` or `.BJ`.
- The adapter calls AKShare's per-symbol `stock_individual_info_em(symbol=...)` endpoint once.
- The smoke test rejects a response for a different security and requires a non-empty name.
- Parquet, quality report, manifest and DuckDB catalog are written only to a temporary GitHub Actions runner directory. No market-wide dataset is downloaded, committed or retained as a repository artifact.
- The normal unit-test workflow remains mocked and offline. A successful mocked test is not evidence that the live endpoint works.

## Next acceptance steps

1. Manually run **Manual AKShare one-symbol smoke test** with the default `600000.SH` (or another single explicit code).
2. Inspect the returned code/name/listing date, quality result, manifest ID and catalog registration.
3. If the endpoint returns an unexpected schema or omits a field, fix the adapter based on the observed response; do not widen the request scope.
4. Keep TQCenter adapter tests offline; arrange separate Windows validation when the desktop environment is available.
