# D05 security-event collection and history audit

## Scope and evidence model

The CNINFO adapter discovers announcement metadata only. It does not infer
ST/*ST, suspension, delisting-risk or delisting semantics from announcement
titles. Human-reviewed event JSONL must bind each approved event to the exact
`security_code` and `source_record_id` in a registered, quality-passed
`security_event_announcements` parent Manifest before publication.

Announcement time, business effective date and event end date remain separate.
Unknown dates remain unknown. The event timeline uses half-open
`[valid_from, valid_to)` intervals and never assumes a pre-history initial state.

## Historical query planning and execution

Create a bounded query plan for an explicit security universe and date range:

```bash
python scripts/plan_security_event_announcements.py \
  --security-codes-file examples/security-universe.txt \
  --start-date 2015-01-01 --end-date 2026-12-31 \
  --output reports/cninfo-security-event-plan.json
```

The planner splits the range into inclusive windows of at most seven calendar
days for each security and each of the three supported CNINFO categories. It
creates deterministic request/run IDs and refuses plans exceeding the
configured request cap.

Execute with resumable checkpoints:

```bash
python scripts/execute_security_event_announcement_plan.py \
  --plan reports/cninfo-security-event-plan.json \
  --checkpoint reports/cninfo-security-event-checkpoint.json
```

After an interrupted run, add `--resume`. Completed requests are skipped only
when the checkpoint fingerprint matches the exact plan. The runner stops when
a query is truncated; the first page is preserved, but the request is not
marked complete. Rebuild a narrower date-window plan before continuing.
The current CNINFO collector intentionally remains one page (up to 30 rows)
per security/category/window, with no automatic retries or pagination.

## Approved event publication

After manually reviewing the source announcement/document and recording the
event semantics and effective date, publish approved JSONL:

```bash
python scripts/publish_security_events.py \
  --input-jsonl reviewed-security-events.jsonl \
  --parent-manifest <announcement_manifest_id> \
  --run-id reviewed-events-batch-001
```

Each approved row must include `security_code`, `source_record_id`,
`event_type` and `revision_id`. The parent announcement supplies the
canonical announcement date/time and source URL. A title match alone is not
approval evidence.

## Historical timeline audit

Audit normalized event Parquet or JSONL:

```bash
python scripts/audit_security_event_history.py \
  --input data/normalized/events/security_events/<file>.parquet \
  --expected-security-codes-file examples/security-universe.txt \
  --output reports/security-event-history-audit.json
```

The audit checks duplicate IDs, announcement/effective-date consistency,
provenance, invalid intervals and same-day conflicting transitions. It builds
risk-warning intervals only from explicit, unambiguous transitions. An
ambiguous transition cuts the preceding interval; the timeline does not bridge
an unknown state across that date. Explicit end dates close intervals.

A security with no event rows is reported as unobserved/unknown, not as a
security that never had a risk event.

## Limitations and acceptance

- A structurally consistent report is not proof of historical completeness.
- CNINFO discovery is bounded by query scope, page limit and the provider's
  returned stock mapping; truncation must be resolved by narrower windows.
- All event semantics and effective dates require review against source
  announcements/documents.
- TQCenter is not yet a validated historical ST-event source.
- Live CNINFO historical coverage and complete ST/*ST histories remain pending
  real-data acceptance.
