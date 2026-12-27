# Live Activity event specification

## Storage and transport

`workflow_events` is an append-oriented event history with unique IDs and a unique `dedup_key`. Events are inserted in the same SQLAlchemy transaction as the meaningful underlying workflow change where possible. `activity.emit()` returns an existing row for an already-used key. Processing and reconciliation start events are updated as their real synchronous task completes or fails; an event is never left as `RUNNING` just to animate a screen.

The browser uses authenticated status polling every five seconds. Polling is the supported local transport and fallback; it reloads history after refresh, has stable timestamp/ID ordering, and reports errors without inventing progress. The event list is limited to 200 rows. Exception users may filter their visible case; document users may filter a document; reconciliation readers may filter a batch. Auditors can review recorded events. Other authenticated users see only event entities their effective permissions expose. System events may have a null actor.

```mermaid
flowchart LR
  API[FastAPI workflow service] -->|same database transaction| DB[(workflow_events + authoritative records)]
  Worker[Existing document / matching task] -->|persisted observable status| DB
  Browser[React Live Activity panel] -->|authenticated GET /activity every 5s| API
  API -->|stable ordered history| Browser
  Browser -->|refresh / reconnect| API
```

Actual Redis/Celery delivery and worker restart behavior remains unverified. Events report what the application has persisted; local task-eager test mode is not evidence of production queue delivery.

## Event fields

Each row contains: `id`, nullable `case_id`, `document_id`, `batch_id`, and `actor_id`, `stage`, `event_type`, `status`, human-readable `message`, nullable related evidence type/ID, nullable attempt number, unique deduplication key, safe structured details, and timestamp. AI prompts, hidden reasoning, credentials, and model internals are never stored in this table.

## Event vocabulary in this phase

| Stage | Events | Status meaning |
|---|---|---|
| Upload | `UPLOAD_RECEIVED`, `PROCESSING_QUEUED` | validated/stored, then waiting in the existing queue |
| Processing / extraction | `PROCESSING_STARTED`, `EXTRACTION_COMPLETED`, `EXTRACTION_REVIEW_REQUIRED`, `EXTRACTION_REVIEWED`, `PROCESSING_FAILED` | actual attempt and terminal result; review is a human checkpoint |
| Matching | `MATCHING_QUEUED`, `MATCHING_STARTED`, `CANDIDATE_IDENTIFIED`, `MATCHING_COMPLETED`, `BATCH_COMPLETED`, `BATCH_FAILED` | observable deterministic service state |
| Exception | `DISCREPANCY_DETECTED`, `EXCEPTION_CREATED`, existing case event kinds | only non-matched results create a case |
| AI investigation | `AI_INVESTIGATION_STARTED`, `AI_INVESTIGATION_COMPLETED`, `AI_INVESTIGATION_FAILED` | provider call and persistence result; failure retains rule-based explanation |
| Approval / amendment | `APPROVAL_REQUESTED`, `APPROVED`, `REJECTED`, `APPROVAL_STALE`, `AMENDMENT_LINKED`, `AMENDMENT_APPROVED` | human decision and linked evidence, attributed to permanent user IDs |
| Reverification | `REVERIFIED`, `REVERIFICATION_FAILED` | existing deterministic fresh check result |
| Report | `REPORT_GENERATED` | successful requested report generation and row count |

`RUNNING`, `QUEUED`, `WAITING_INPUT`, `RETRYING`, `FAILED`, and `DONE` are backed by actual application status. The UI only animates a genuine queued/running event and shows the real attempt/error text.

## Authorization and recovery

Every poll resolves bearer token, session ID, active workspace, and grant server-side. The API filters the query before returning rows and returns only a bounded result set. Case/document/batch filters are checked against the active permission set. On refresh, the browser repeats the same authenticated GET and receives persisted history. There is no client-supplied event mutation endpoint.
