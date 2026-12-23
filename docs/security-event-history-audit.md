# D05 security-event history audit

## Purpose

The existing D05 flow keeps CNINFO announcement metadata separate from
human-reviewed event semantics. Approved event rows must reference a registered
announcement by both security code and source record ID before publication.

This audit adds a deterministic, offline review report over normalized
`security_events` rows. It is not a collector and does not infer ST/*ST events
from titles, current status lists, missing bars, or absent event rows.

## Output

`audit_security_event_history()` reports:

- duplicate event IDs and invalid effective intervals;
- risk-warning events without effective dates;
- missing source-record provenance or announcement time;
- conflicting risk transitions for the same security/effective date;
- expected securities with no observed event rows, explicitly classified as
  unknown rather than as securities with no historical events;
- half-open risk-warning state intervals reconstructed only from explicit,
  unambiguous effective transitions.

The first known interval starts at the first explicit effective transition.
The state before that date remains unknown. Conflicting transitions are not
arbitrarily ordered or resolved.

## CLI

Audit normalized Parquet or reviewed-event JSONL:

```bash
python scripts/audit_security_event_history.py \
  --input data/normalized/events/security_events/<file>.parquet \
  --expected-security-codes-file examples/security-universe.txt \
  --output reports/security-event-history-audit.json
```

The expected-security file is optional. A security with no event rows is
reported as unobserved/unknown; it is never classified as having no events.
The CLI exits with code 2 for structural errors. Warnings remain in the report
for review and do not imply complete historical coverage.

## Current limitations

- A structurally consistent report is not proof of historical completeness.
- Announcement discovery remains bounded by the CNINFO query scope and page
  limit; truncated queries require additional collection windows.
- Event semantics and effective dates still require human review against the
  source announcement/document.
- TQCenter and other providers are not marked as validated event sources.
- Live source coverage and historical ST/*ST completeness remain pending.

## Offline validation

Run:

```bash
pytest tests/unit/test_security_event_history_audit.py tests/unit/test_security_event_history_audit_cli.py
```
