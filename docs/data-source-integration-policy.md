# GitHub CI Data-Source Integration Policy

Last updated: 2026-12-18

## Purpose and boundary

This repository develops and verifies A-share data-source adapters and prepares
the software for users to run full historical and market-wide collection locally.
GitHub Actions is a code-validation and bounded integration-test environment;
it is not a production data-collection environment.

This policy applies to **every current and future data source and every data
domain**, including but not limited to TQCenter, AKShare, BaoStock, efinance,
exchange disclosures, financial statements, corporate actions, index/industry
constituents, events, and market bars.

## Allowed in GitHub Actions

- Offline unit tests using fixtures and mocked provider responses.
- Small live integration tests to verify connectivity, authentication if any,
  endpoint availability, response shape, field mapping, code/date identity,
  units, null handling, normalization, and error handling.
- A single explicitly selected security by default. A test may use a few
  explicitly enumerated securities only when the endpoint requires comparison.
- A short, explicitly bounded date interval when validating a time-series
  endpoint. The interval and expected maximum response size must be stated in
  the workflow/script.
- Temporary test outputs needed to validate serialization, quality checks,
  manifests, hashes, and DuckDB catalog registration.

## Prohibited in GitHub Actions

- Full-market or all-symbol downloads.
- Unbounded or full-history requests.
- Iterating the complete security universe, all sectors, all indexes, or all
  financial-report periods.
- Bulk crawling, scheduled production collection, retries that expand the
  requested universe, or silently widening a date range after empty results.
- Committing downloaded market data, or retaining it as a normal workflow
  artifact/cache.
- Treating a successful sample request as proof that an entire provider/domain
  is complete or production-ready.

## Required controls for every live test

1. The test must be explicitly scoped: source, endpoint/domain, symbol count,
   and date range (if applicable) are visible in workflow inputs or code.
2. The default is one symbol and a small bounded request. Any exception must
   be justified and capped in code, not left to an unconstrained user input.
3. Validate returned symbols and dates against the requested scope; fail if
   the provider returns unexpected rows.
4. Apply request timeouts and bounded retries. Never retry by switching to an
   all-market endpoint or expanding the requested scope.
5. Write outputs only to a temporary runner directory; do not commit or upload
   collected datasets as workflow artifacts.
6. Keep ordinary CI deterministic and offline with mocked data. Live tests are
   separate integration checks and must not replace unit coverage.
7. Record exactly what was tested and what remains unverified in the relevant
   progress document. A sample for one endpoint does not validate other
   endpoints from the same provider.

## Local collection

Full-market, full-history, incremental, and scheduled collection belongs in
the user's own local environment after the adapter, schemas, storage layout,
resume/checkpoint behavior, rate limiting, and data-quality controls are ready.
The repository should provide the code, configuration, documentation, and
tests to support that local execution; GitHub Actions must not perform that
collection on the user's behalf.

## Review checklist for new adapters/workflows

- [ ] No all-market endpoint is called by CI.
- [ ] No unbounded symbol/date loop is reachable in CI.
- [ ] One-symbol or otherwise explicitly capped request is enforced in code.
- [ ] Returned data is checked against requested symbols/date bounds.
- [ ] Timeouts and retry limits are configured.
- [ ] Test output is temporary and not committed or retained as a dataset.
- [ ] Mocked offline tests cover mapping and failure cases.
- [ ] Live-test evidence is documented without overstating domain coverage.
