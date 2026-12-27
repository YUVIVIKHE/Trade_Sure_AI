# Knowledge Governance

## Roles and maker-checker

- `knowledge:manage` is restricted to the Admin workspace. It uploads, versions, reprocesses, reindexes, and archives sources.
- `knowledge:approve` is granted to Admin and Supervisor/Approver. A reviewer cannot approve a source they uploaded.
- Operations and investigators can retrieve only approved, current, effective sources through their existing exception/AI permissions.
- Read-only Auditor cannot upload, approve, process, or archive. Pending source text is not exposed to roles without management/review capability.

## Lifecycle

The implemented lifecycle is `PROCESSING` → `DRAFT` or `READY_FOR_REVIEW` → `APPROVED` → `SUPERSEDED` or `ARCHIVED`; ingestion failures become `FAILED`. `review_status` and `approval_status` are separately persisted. Admin uploaders can save an indexed draft and submit it later for review. A failed, draft, or unreviewed document never participates in active retrieval.

When a new version is uploaded, the previously approved version remains current while the new version awaits review. On independent approval of the new version, the previous active version becomes `SUPERSEDED`. Historical retrieval is opt-in; active retrieval includes only current `APPROVED` records whose effective dates include the current date. Archive is soft retirement; original bytes and history are preserved.

SHA-256 duplicate detection is global across knowledge uploads and protected by a partial unique index. Uploads preserve original bytes under generated storage keys. Reprocessing is prohibited for an active approved version; upload a new version for source-content changes. Vector-only reindex keeps text and approval unchanged.

## Evidence and audit

Approval, archive, processing, reprocessing, reindex, and retrieval create persistent workflow activity records and audit log entries where applicable. Knowledge events use `related_type=knowledge_document` because `workflow_events.document_id` is the foreign key for trade documents, not policy documents. Events store operational counts, mode and IDs, not prompts or private reasoning.

The current approved knowledge snapshot is part of the investigation evidence hash. If an approved source is activated or archived, or an effective-date window changes at a date boundary, rereading a prior investigation marks it stale. Source excerpts are validated against the live source document, exact chunk, version, approval state, and effective date before they enter an agent finding.

## Synthetic corpus

`python -m app.cli seed-knowledge-demo` loads only labeled fictional demonstration materials, requires distinct admin uploader and approver identities, and refuses production environment. It includes price and quantity discrepancies, missing broker confirmation, duplicate and ambiguous identities, settlement dates, standing settlement instructions, independent approval, amendment reverification, escalation, contradictory price guidance, pending/unapproved and prompt-injection fixtures, an irrelevant cafeteria note, and a versioned superseded guide. Every source states that it is fictional and has a `fictional://TRADE-SURE-DEMO/...` reference. No content is attributed to a real regulator, exchange, depository, bank, or broker.

## Rule and workflow boundary

Knowledge approval never changes deterministic reconciliation rules. Agent advice cannot apply a policy as a financial rule, amend trade data, approve a workflow action, send a message, or settle. Existing Phase 11 approval and deterministic reverification remain authoritative.
