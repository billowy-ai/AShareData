# TQCenter Windows Evidence Collector

This tool runs on the Windows machine that has the local Tongdaxin TQCenter client installed. It creates a reproducible evidence package for AShareData development and API-contract verification.

## Requirements

- Windows with the local TQCenter client installed and configured.
- The Python environment that can import `tqcenter`.
- Python 3.10+ recommended.
- pandas is optional for the collector itself, but is recorded when installed.

Do not run this script in GitHub Actions or Linux CI. It is a manual, local evidence collection utility.

## First run

From the repository root, in the configured Windows Python environment:

```powershell
python scripts/tqcenter_evidence_collector.py --plan configs/tqcenter/evidence-phase-1.json --output .\evidence --zip
```

The generated ZIP is under `.\evidence\TQCenter-Evidence-<timestamp>.zip`. Upload that ZIP to the AShareData development conversation for review.

## Plan format

Each call contains:
- `request_id`: stable identifier within this package.
- `endpoint`: allowlisted local TQCenter method name.
- `parameters`: exact keyword arguments passed to that method.

The collector does not guess or rewrite API parameters. It executes the plan exactly as written, captures the raw return structure, and records errors without stopping later calls.

Only explicitly named securities are accepted, with at most 10 securities per call. Date ranges are capped at 4,000 calendar days per call. At most 100 calls are allowed in one run. The collector has no retry loop and never discovers or downloads the full market automatically.

## Output structure

```text
TQCenter-Evidence-<id>/
  manifest.json
  environment.json
  plan.json
  collection_summary.json
  responses/
    0001-<endpoint>.json
  errors/
    0002-<endpoint>.json
```

For pandas DataFrames, the response JSON preserves:
- original index values and index name;
- column order and names;
- dtype metadata;
- records.

The manifest contains SHA-256 and byte size for each response file. Failed requests retain exception type, message, traceback and parameters.

## Important data handling rules

- Keep the complete ZIP as produced; do not manually edit or rename response files.
- Do not upload passwords, account identifiers, private watchlists, holdings, trading records or API credentials.
- Do not treat a successful API call as proof of historical completeness or business correctness.
- The phase-1 profile uses unadjusted daily bars only. Adjustment experiments will be a separate controlled profile.
- `get_sector_list` and other endpoints with not-yet-confirmed local parameter signatures must not be guessed into a plan. We will add them after inspecting the actual local method signature/documentation and confirming the call shape.
- If the local client has not downloaded the requested history, the collector records the actual response; it does not silently fill or fabricate data.

## Adding further phases

Create another JSON plan using the same structure. Keep each profile bounded and focused. Suggested later profiles:
- Phase 1B: front/back adjustment and end-date adjustment experiments.
- Phase 2: dividend factors, ex-day details and share-capital history.
- Phase 3: professional financial statements.
- Phase 4: industry/concept block catalogue and membership snapshots.
- Phase 5: limit-up/down and market/sector/stock statistics.

Do not put all phases into one large run. Each evidence package should be small enough to inspect and retry safely.
