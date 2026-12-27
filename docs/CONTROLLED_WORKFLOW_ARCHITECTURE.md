# Controlled workflow architecture

Phase 11 adds controlled case transitions while retaining the existing modular FastAPI application, PostgreSQL models, deterministic matching engine, React case detail and report surfaces. The worker still handles ordinary document and batch jobs. Approval does not enqueue a worker and does not close an exception; an authorized user explicitly starts synchronous deterministic reverification after approval. Redis/Celery remain required for production background execution and are not simulated by this change.

```mermaid
flowchart TD
    Detect[Exception detected from immutable result] --> Investigate[Investigation and case notes]
    Investigate --> Request[Correction or risk acceptance request]
    Request --> Checker{Independent authorized checker}
    Checker -->|Reject| Rejected[Approval rejected]
    Rejected --> Investigate
    Checker -->|Accept risk| Accepted[Accepted unresolved]
    Checker -->|Approve correction| Pending[Corrective action approved / reverification pending]
    Pending --> Verify[Fresh deterministic comparison of current records]
    Verify -->|Identity, data, or financial check fails| Failed[Reverification failed; discrepancy remains]
    Failed --> Request
    Verify -->|All mandatory checks pass| Reconciled[Reconciled]
    Request -->|Approve exclusion| Excluded[Trade excluded]
    Reconciled --> Closed[Case closed]
```

```mermaid
sequenceDiagram
    actor Maker
    actor Checker
    participant API
    participant DB as PostgreSQL
    participant Engine as Deterministic matcher
    Maker->>API: Upload corrected confirmation in Document Center
    API->>DB: Preserve document, extraction rows, SHA-256
    Maker->>API: Link extracted row to case and target broker trade
    API->>DB: Store immutable amendment snapshot and revisions
    Maker->>API: Request approval
    API->>DB: Store result, rule, trade revisions and document hashes
    Checker->>API: Approve or reject
    API->>DB: Lock approval/case/trades; reject stale or self decision
    API->>DB: Apply approved change; record correction and audit event
    API-->>Maker: REVERIFICATION_PENDING
    Maker->>API: Start reverification
    API->>Engine: Compare latest current internal and broker records
    Engine-->>API: Match result, differences, exposure, blockers
    API->>DB: Persist version-bound verification history and audit event
    API-->>Maker: RESOLVED only after every mandatory check passes
```

## State and source of truth

`workflow_cases.status` remains the single lifecycle state. New values are `REVERIFICATION_PENDING`, `REVERIFICATION_FAILED`, `ACCEPTED_UNRESOLVED`, and `EXCLUDED`; existing `RESOLVED` is reached only after a passing reverification or remains historical data from earlier application versions. The immutable `reconciliation_results` row remains the original batch result. Current verification facts are appended to `workflow_cases.reverification.history`, and the API reports both immutable source result and current workflow status.

The authoritative financial calculation remains `app.engine.matching` with `Decimal`. Verification compares the current bank and broker rows against the active versioned matching rules. It checks identity and all configured comparable fields, source validation status and `trade_value == quantity × price` flags. A zero price/quantity gross difference alone cannot pass if identity or a required check differs.

## API surface

- `POST /api/v1/exceptions/{case_id}/amendments`: link an extracted row from an existing processed broker document to the exception's broker trade.
- `POST /api/v1/approvals`: supports `AMEND_CONFIRMATION` with an `amendment_id`; existing `AMEND_TRADE`, `ACCEPT_EXCEPTION`, and `EXCLUDE_TRADE` remain supported.
- `POST /api/v1/approvals/{approval_id}/approve|reject`: maker-checker decision with optimistic evidence validation.
- `POST /api/v1/exceptions/{case_id}/reverify`: authorized synchronous deterministic check. Identical retries after a failed run are idempotent; a new approved correction permits another run.
- Exception, batch-result and report APIs expose workflow status and latest verification alongside the immutable source result.

Upload and extraction continue through the existing `POST /api/v1/documents/upload` and document processing flow. The amendment link endpoint accepts only an extracted `BROKER_CONFIRMATION` row and rejects mismatched trade reference, ISIN, side, currency, counterparty or dates.

## Database migration

Alembic `0002_controlled_workflow` adds a `Trade.revision`, extends case status storage, stores reverification facts and approved action identity on cases, and creates `case_amendments` with a uniqueness constraint over case/document/source row. `0003_amendment_consumption` adds a single-use state so approved evidence cannot be reused. Neither migration rewrites historical result snapshots or resets data. The development clear-data utility explicitly includes the new amendment table.

## Accepted and excluded outcomes

Risk acceptance becomes `ACCEPTED_UNRESOLVED` and retains original exposure. Exclusion becomes `EXCLUDED`. Neither state is included as reconciled. Batch summaries remain immutable snapshots; dashboard and exports now show lifecycle status separately so an old mismatch row is not silently rewritten after correction.

## Boundaries

Reverification runs synchronously in the authenticated API request. There is no durable reverification job or crash-recovery queue in this phase. Existing Redis/Celery, Docker and readiness blockers remain release blockers. Settlement readiness is not represented or inferred.
