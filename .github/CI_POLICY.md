# Batch CI policy

## Purpose

CI runs automatically after a development batch is ready, not after every source-code commit.

## Development workflow

1. Continue normal implementation commits on `future`. Ordinary source, test, and documentation changes do not start CI.
2. Accumulate related changes until a coherent module, milestone, or fix batch is complete.
3. Update `.github/ci/batch-ready` once for that batch. Include a unique batch identifier, scope, and short change summary in the file.
4. Push that marker update to `future`. It starts exactly one consolidated Batch CI workflow.
5. Review the single test report. Fix failures and rerun only the failed jobs where possible; do not rerun unrelated focused workflows.

## What the automatic batch run does

- Compiles `src` and `scripts`.
- Installs the project runtime and development dependencies.
- Runs the complete local test suite once.
- Does not download full market datasets or perform bulk collection.
- Does not call live data providers on automatic push runs.

## Bounded live-data checks

Live smoke checks are optional and only run when manually dispatching Batch CI with `live_smoke=true`. They are limited to short calendar samples and one security / short date range.

## Manual focused workflows

Existing module-specific workflows remain available through `workflow_dispatch` for targeted diagnosis. They are not automatic batch triggers.

## Branch and frequency rules

- Development branch: `future`.
- `main` is not modified by this policy.
- One marker update per completed batch; do not update it for every commit.
- Avoid parallel full-suite runs. Batch CI uses a shared concurrency group and does not cancel an active run.
