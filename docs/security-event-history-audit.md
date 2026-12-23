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
pytest tests/unit/test_security_event_history_audit.py
```
