# Evidence Passport 2.0 Architecture

## Scope

The passport is a read-only projection of saved TradeSure records. It does not independently adjudicate trades or recalculate authoritative financial outcomes. `GET /api/v1/passports/{result_id}` composes the original reconciliation `Result`, its immutable bank and broker snapshots, linked trades/documents, correction history, case, approvals, amendments, reverification history, investigation runs, knowledge citations, workflow events, and audit references. PDF, JSON, and CSV exports serialize that projection. A separate append-only snapshot records a finalized view.

## Components

```mermaid
flowchart LR
  UI[Trade Passport page] --> API[FastAPI passport router]
  API --> AUTH[Permission checks]
  API --> PROJ[Evidence Passport projection service]
  PROJ --> DB[(PostgreSQL / SQLAlchemy records)]
  PROJ --> STORE[Configured document storage]
  PROJ --> MAN[Canonical manifest and SHA-256]
  API --> SNAP[Append-only finalized snapshot]
  API --> EXP[PDF / JSON / CSV exporter]
  API --> EVT[Audit log and workflow activity]
```

Document bytes are independently checked only with local storage. S3 and other object-store files are marked `NOT_INDEPENDENTLY_VERIFIED`; viewing a passport does not trigger external storage requests. Missing provenance is shown as not recorded.

## Current workflow view

```mermaid
flowchart TD
  D[Uploaded source document] --> X[Saved extraction rows and field provenance]
  X --> M[Deterministic reconciliation result and rule snapshot]
  M -->|Matched| R[Reconciled outcome]
  M -->|Mismatch or review| C[Exception case]
  C --> I[Investigation, approvals, amendment evidence]
  I --> A[Approved corrective action]
  A --> V[Mandatory fresh reverification]
  V -->|No blockers and zero discrepancy| R2[Reconciled outcome]
  V -->|Remaining discrepancy| U[Unresolved or failed reverification]
  C -->|Accepted by authorized workflow| AU[Accepted unresolved]
  D --> P[Current Evidence Passport projection]
  M --> P
  C --> P
  I --> P
  R2 --> P
  U --> P
  AU --> P
  P --> F[Finalize eligible outcome and preserve snapshot]
```

`APPROVED` records an approved corrective action. It does not by itself establish a reconciled trade. `ACCEPTED_UNRESOLVED`, `RECONCILED`, and settlement readiness remain distinct fields. Settlement readiness is false unless stored reverification is reconciled with no blocking conditions; a settlement system acknowledgement is not present in the source model.

## Authorization and API

Read requires both `exceptions:read` and `documents:read`. Export and snapshot creation additionally require `reports:export`. Integrity check is a user-triggered, audited read. Current mutable projection and immutable snapshot endpoints are separate. The page is at `/passports`; result-level links are available from reconciliation and exception detail.

## Execution modes

Investigation fields retain source run and per-agent execution modes, statuses, tool summaries, factual results, hypotheses, missing evidence, and warnings. The passport does not claim a provider ran when a stored run says local/simulated, and does not include hidden reasoning.
