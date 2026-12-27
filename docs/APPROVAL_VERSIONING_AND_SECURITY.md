# Approval versioning and security

## Previous defect

Before Phase 11, `services.workflow.decide` locked the approval and case, applied an approved correction, then set the case to `RESOLVED` without generating or checking a fresh reconciliation result. `Approval.payload` contained the requested mutation but no immutable version of the underlying evidence. Two pending requests on different cases could therefore refer to the same mutable trade, and the older request could overwrite a newer correction.

## Approval evidence captured

At request creation, the backend overwrites any client-supplied reserved key and stores a server-generated `_evidence` object in the approval payload. It binds:

- Original immutable result and batch identifiers.
- The batch's rule version and the currently active rule version at decision time.
- Every bank, broker and related trade ID with revision, source document ID and SHA-256, normalized-values hash and excluded state.
- For a linked amendment, amendment ID, source trade revision and normalized-values hash; the amendment also stores the target revision, extracted values and source file SHA-256.

The approver remains attributable through `requested_by`, `decided_by`, decision timestamp and comment. The existing database maker-checker constraint and row locks remain active. A maker cannot decide their own request. Only users with `approvals:decide` reach the decision endpoint. Duplicate pending requests remain protected by the unique partial index on case ID.

## Decision sequence

On approve, the service locks approval, case and referenced trades and validates all captured revisions and hashes. A stale approval is committed as `STALE`, given a decision timestamp and audit event, and returns HTTP 409 without applying any trade update. A new request and independent review are required. A rule-set change after request creation also makes the request stale.

On rejection, the request becomes `REJECTED`, the case returns to investigation, and later decisions on that approval are rejected. On a corrective approval, trade mutation and `TradeCorrection` history are committed together, source `raw` data is preserved, `Trade.revision` increments, and case state becomes `REVERIFICATION_PENDING`. Approval alone never makes the case reconciled.

`ACCEPT_EXCEPTION` records `ACCEPTED_UNRESOLVED` with reason and original exposure. `EXCLUDE_TRADE` increments the trade revision, marks it excluded, and records `EXCLUDED`; this is not a match. Direct low-priority resolution also maps to accepted unresolved rather than claiming financial reconciliation.

## Concurrency and retries

Approval and case row locks serialize decisions. Trade revision and normalized-value checks prevent an old approval from overwriting a later mutation. An identical retry of a completed failed reverification returns its stored result; a newly approved correction changes the case to pending and enables a new check. Repeated approval decisions return HTTP 409. Concurrent approvals remain protected by the existing unique pending-approval index.

The reverification request is synchronous. Its transaction stores result facts, versions, history, case state and audit event together. Redis/Celery worker recovery for this action has not been implemented or verified. The two existing Phase 10.1 infrastructure blockers (real Redis/Celery availability and Docker) remain.

## Audit fields

The append-only application audit records include actor identity, approval/amendment identifiers, evidence versions and hashes, previous source exposure, decision reason/comment, current rule version, current trade revisions, verification status, exact decimal exposure and failed checks. Case events provide the user-facing activity timeline. The evidence structure is prepared for future Evidence Passport work but does not claim to implement that later architecture.

## Security boundaries

- Server-side permissions remain authoritative; the UI only hides or disables actions as a convenience.
- Rejected, decided and stale approvals cannot be reused.
- An amendment link must reference a processed broker confirmation row. It must match the original case's trade reference, ISIN, side, currency, counterparty, trade date and settlement date.
- The original document remains immutable in storage. The amendment is stored as a separate document and row; an approved copy into the target canonical trade is recorded as a correction with source `AMENDMENT`.
- LLM or AI investigation content does not perform financial calculations or decide verification status.
- No dynamic role selection, external API, cloud deployment or production settlement gate was added.

## Migration

`backend/alembic/versions/0002_controlled_workflow.py` and `0003_amendment_consumption.py` are additive. They add trade revision, case reverification JSON and approved action ID, expand the case status column, add immutable amendment-link snapshots with a uniqueness constraint, and track consumption of approved amendment evidence. They do not truncate or reset databases. The local test fixture upgrades an isolated test DB and resets only its own schema; the development migration check is reported separately in the Phase 11 test report.
