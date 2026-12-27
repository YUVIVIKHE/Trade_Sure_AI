# Connected trade lifecycle architecture

The lifecycle is a read-only projection over the existing document, processing-job, trade, batch, result, exception, AI analysis, approval, amendment, and reverification records. It does not add a competing state machine. Dashboard is the entry point; the persisted workflow state comes from those existing records.

```mermaid
flowchart TD
  D[1 Dashboard / batch entry] --> U[2 Document upload]
  U --> P[3 Existing document processing]
  P --> E[4 Existing extraction and standardization]
  E --> R{5 Extraction review needed?}
  R -->|yes, human checkpoint| E
  R -->|valid evidence| I[6 Internal and broker record identification]
  I --> M[7 Deterministic trade matching]
  M --> X[8 Discrepancy calculation]
  X --> V[9 Existing mandatory financial validation]
  V --> C{10 Exception created?}
  C -->|clean match| O[15 Final reconciliation output]
  C -->|exception| AI[11 Optional existing AI investigation]
  AI --> H[12 Independent supervisor approval]
  H -->|reject or accept unresolved| O
  H -->|approved corrective action| A[13 Applied amendment / source amendment]
  A --> RV[14 Mandatory deterministic reverification]
  RV -->|all checks pass| O
  RV -->|blocking conditions remain| EI[Exception remains open for investigation]
  EI --> H
```

## Stage source mapping

| # | Stage | Observed source and behavior |
|---:|---|---|
| 1 | Dashboard / case initialization | Existing `Batch` and `Result`; dashboard is not itself a saved job stage. |
| 2 | Document Upload | Stored `Document` rows and original-file storage keys. |
| 3 | Document Processing | `Document.status` and persisted processing jobs. Failed jobs block; classification requests wait for a person. |
| 4 | Data Extraction | Persisted `Trade` rows, source document, extraction method and warnings. |
| 5 | Extraction Review | Existing trade validation status. Flagged data waits for a user review; no stage is marked complete until the stored trade is valid. |
| 6 | OMS / Internal Record Selection | Existing `Result.bank_trade_id` and source snapshot. The current project has no external OMS and no separate manual candidate-selection endpoint; absence is shown as blocked. |
| 7 | Trade Matching | Existing deterministic reconciliation service and batch status. No LLM participates in authoritative matching. |
| 8 | Discrepancy Detection | Existing `Result.status`, `differences`, and exact decimal exposure. |
| 9 | Settlement Validation | Existing `financial_flags` and settlement-date checks. No new settlement engine is introduced. |
| 10 | Exception Creation | Existing `Case` exists for non-matched results. Clean matches skip this stage. |
| 11 | AI Investigation | Existing optional structured single-provider analysis. Clean matches skip it; unavailable AI does not block deterministic workflow. |
| 12 | Supervisor Approval | Existing approval record and maker-checker decision. Rejection and accepted-unresolved remain distinct from reconciliation. |
| 13 | Amended Confirmation | Existing linked amendment evidence. It is skipped for clean matches and for direct trade amendments that do not use a replacement confirmation. |
| 14 | Reverification | Existing mandatory deterministic `workflow.reverify`; only successful verification produces resolved/reconciled state. |
| 15 | Final Reconciliation Output | Original matched result or successful reverification. An accepted unresolved exception is not reported as reconciled. |

The lifecycle endpoint returns the 15 items with `DONE`, `PENDING`, `RUNNING`, `WAITING_INPUT`, `WAITING`, `BLOCKED`, or `SKIPPED`, plus the observed source and next action where known. It derives these values on each read; it does not persist artificial animation state. The exception-detail view links source documents and the existing reconciliation result. Role handoffs use the active workspace and existing APIs. `RECONCILIATION_SPECIALIST` counts are scoped to the latest completed batch so repeat runs do not inflate its current queue.

Mandatory checkpoints remain: classification and low-confidence review, authorized corrective request, independent approval, and fresh reverification. Ambiguous or missing evidence remains blocked. No browser flow in Phase 12 bypasses the Phase 11 approval/evidence checks.
