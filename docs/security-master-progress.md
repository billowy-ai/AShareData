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
| BaoStock single-security adapter | Live sample passed | \`query_stock_basic(code=...)\`; one requested security only |
| Bounded collector contract | Done | Explicit request scope; collector accepts 1..10 codes; live smoke passes exactly one |
| NORMALIZED Parquet publication | Done | Security pipeline and quality validation |
| Manifest, SHA-256 and DuckDB catalog registration | Done | Integration test verifies manifest round-trip and catalog lookup; live smoke also registered manifest |
| AKShare live endpoint verification | Failed upstream | Run #1 for 600000.SH reached the adapter; Eastmoney response was not valid JSON; no rows were published |
| BaoStock live endpoint and full-pipeline verification | Passed | Run #7, 600000.SH returned 浦发银行, IPO date 1999-11-10, status listed; quality passed, manifest and DuckDB registration succeeded |
| TQCenter live verification | Deferred | Requires the user's Windows TQCenter environment; do not run in GitHub Actions |

## Verified BaoStock sample

- Workflow: [Run #7](https://github.com/billowy-ai/AShareData/actions/runs/50200690978)
- Requested and returned code: \`600000.SH\`
- Name: 浦发银行
- Listing date: \`1999-11-10\`
- Delisting date: null
- Status: \`listed\`
- Rows normalized: 1
- Quality validation: passed
- Manifest ID: \`ed4e3a1ff191ff35f268c72ec10ba90b4bf60238a281c9e2ed364edc14b4949c\`
- DuckDB Catalog registration: passed
- Files were written to a temporary runner directory and were not committed.

Unit/integration CI: [Test security master #11](https://github.com/billowy-ai/AShareData/actions/runs/50200559950) passed.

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
- The live workflow supports choosing one source and one code. Push-triggered
  live validation only runs for a commit message containing
  \`[run-akshare-one-symbol-smoke]\`.

## Next acceptance steps

1. Keep BaoStock security-master support as a validated single-symbol option,
   not as evidence that every BaoStock dataset/domain is validated.
2. Keep AKShare's Eastmoney basic-info endpoint unverified until its upstream
   response can be obtained and parsed reliably.
3. Add only narrowly scoped live checks for additional datasets, with one
   security or a small explicit date range per run.
4. Keep TQCenter adapter tests offline; arrange separate Windows validation
   when the desktop environment is available.
