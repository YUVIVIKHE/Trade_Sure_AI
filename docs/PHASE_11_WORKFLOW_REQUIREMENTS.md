# Phase 11 workflow requirements — prepared only

**No Phase 11 implementation is included in Phase 10.** These requirements describe the observed failure and proposed correction for separate approval. Baseline `aa9a996`, reviewed 26 December 2026.

## Exact current behavior

`backend/app/api/workflow.py:approve` invokes `services/workflow.decide`, then serializes the approval. `decide` locks the approval and case, refuses already-decided/self-decided requests, applies an amendment or exclusion, unconditionally sets the case to `RESOLVED`, writes event/audit records and commits. It never calls the reconciliation engine, queues `run_batch`, or verifies a new result. Neither the route nor `frontend/src/pages/Workflow.tsx:Approvals` queues a follow-up reconciliation. UI mutation invalidation merely refreshes queries.

`services/reconciliation.run` produces immutable result snapshots in a separate batch, creating a new case for every unmatched result. A manual rerun does not link its result to, reopen or supersede the old resolved case. `services/workflow.update_ticket` accepts closure when the old case is resolved/closed. `frontend/src/pages/ExceptionDetail.tsx` offers case closure after resolution. Reports and dashboards continue to use stored result snapshots. There is no settlement-ready state or settlement execution gate.

```mermaid
flowchart TD
    Upload[Upload and classify documents] --> Extract[Extract / normalize / human review]
    Extract --> Batch[User starts reconciliation batch]
    Batch --> Match{Deterministic match}
    Match -->|Matched| Report[Immutable matched result / reports]
    Match -->|Difference or review issue| Case[OPEN exception]
    Case --> Work[Assign / investigate / ticket / email]
    Work --> Request[PENDING_APPROVAL]
    Request --> Check{Different authorized checker decides}
    Check -->|Reject| Progress[IN_PROGRESS]
    Progress --> Work
    Check -->|Approve amendment or exclusion| Change[Apply trade changes]
    Change --> Resolved[RESOLVED immediately\nNo fresh reconciliation]
    Check -->|Accept exception| Resolved
    Resolved --> Close[Case / ticket may close]
    Change -. User manually starts another batch .-> Batch
    Report -. No implemented settlement gate .-> Missing[Settlement readiness unproven]
```

## Independently executed examples

Synthetic trade: quantity 200, internal price INR 1,500, broker price INR 1,505. Exact computed gross amounts: INR 300,000 and INR 301,000; discrepancy INR 1,000.

| Scenario | Current observed result | Required future result |
|---|---|---|
| Checker approves broker price INR 1,502 and coherent gross INR 300,400 | Approval APPROVED; old case RESOLVED; old snapshot MISMATCH/1,000; no new batch. Manual rerun MISMATCH/400 | Corrective action approved, residual INR 400 retained as unresolved; no settlement-ready claim |
| Checker approves broker price INR 1,500 / gross INR 300,000 | Same immediate old-case resolution; manual rerun MATCHED/0 | Resolution only after linked fresh deterministic result proves success |
| Checker rejects | Case IN_PROGRESS; no trade amendment | Preserve with complete decision/evidence history |
| Admin maker decides own request | 403 | Preserve server and database maker-checker |
| Incorrect trade identity | 422 at request creation | Revalidate identity at decision and reverification |
| Repeated request while pending | 409 | Preserve or explicitly idempotent replay |
| Repeated decision | 409 | Preserve or explicitly idempotent replay without duplicate side effects |
| Two simultaneous checkers on one request | Exactly one 200 and one 409, one approved event | Preserve transactional serialization |
| Pending partial amendment on run A; full amendment on run B approved first; then old request A approved | Old request accepted and overwrites newer correction to INR 1,502 | Reject stale evidence/version with no partial mutation |

Characterization tests in `backend/tests/test_phase10_stabilization.py` intentionally assert current bad behavior to document it. They **must change** during Phase 11; passing them is not approval of the business outcome.

## Required semantic separation

1. **Approved corrective action:** a second person authorized a specific version-bound mutation. It does not establish reconciliation success.
2. **Accepted unresolved exception:** business risk was explicitly accepted by authorized policy, but a discrepancy remains. Keep exposure and reasons visible; do not label the trade reconciled.
3. **Successfully reconciled trade:** a fresh deterministic comparison of the relevant current records passed identity, mandatory fields, confidence, currency and financial checks under a recorded rule version.
4. **Settlement-ready trade:** a future explicit policy gate passes after reconciliation and all blocking reviews/approvals. Phase 10 has no such implemented gate; approval or zero exposure alone is insufficient.

## Proposed corrections and acceptance requirements

- Bind each request to trade revisions, source fingerprints, result/batch identity, counterpart records and rule version. Lock in a consistent order and reject stale/outdated/reassigned/excluded evidence at decision time. Consider related-trade groups as well as bank/broker IDs.
- Apply correction transactionally, retain the original raw data, record the authorized maker/checker and before/after state, and schedule a durable, idempotent reverification. Define queued/running/failed correction states without falsely resolving during a service failure.
- Reconcile the complete identity group against current authoritative internal and broker evidence, not just a single mutated value. Reject incorrect reference/ISIN/side/currency/counterparty combinations and ambiguous/duplicate candidates.
- Preserve immutable prior results, and link correction, decision and fresh result explicitly. Avoid multiplying active unresolved cases for the same business exception; define supersession/reopening and historical reporting rules.
- A partial correction must show INR 400 outstanding and remain unresolved; a full correction must show INR 0 and a fresh matched result before resolution. A price-only amendment with inconsistent gross must remain blocked for review.
- Accepted exceptions must retain financial exposure and a distinct accepted-but-unreconciled state. Exclusion is a decision about eligibility, not proof that the surviving group reconciles.
- Close tickets/cases only under explicit new lifecycle rules. Prevent closure through an old resolved case when current evidence remains mismatched or reverification failed.
- Handle concurrent requests/decisions/retries and worker crashes with one durable side effect. Concurrent idempotency-key insertion should produce replay/conflict, not a generic server error.
- Direct extraction review after a record was used, especially invalid records and ambiguous `related_trade_ids`, must invalidate relevant approval evidence or use an explicit controlled correction path.
- UI must distinguish snapshot exposure from latest verified exposure, accepted risk from matched trades, and approved changes from settlement readiness. Keep current visual identity and API consumers compatible through documented migration.
- Test broker price mismatch, partial/full amendment, rejection, self-approval, incorrect identity, stale evidence/rules, duplicate requests, two checkers, conflicting cases sharing one trade, worker loss, unavailable queue/database, retries, persistent restarts, export consistency and authorization across all four roles.

Do not add seven-agent orchestration, hybrid RAG, risk prediction, broker inbox integration or deployment as part of this workflow correction. Phase 11 readiness is for planning only until the Phase 10 blockers and this critical defect are explicitly reviewed.
