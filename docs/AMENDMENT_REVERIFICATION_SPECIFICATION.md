# Amendment and mandatory reverification specification

## Amendment flow

1. Operations uploads a corrected confirmation with the existing Document Center upload path. The document is classified and extracted through the existing supported PDF, XLSX, XLS, CSV or DOCX pipeline. The document and raw extracted values stay separate from the original.
2. On the exception page, the user links a processed broker document row to the existing broker trade and enters a correction reason. The server checks document type/status, ownership of the selected row and required identity fields. A row for another reference, ISIN, side, currency, counterparty, trade date or settlement date is rejected.
3. The server writes `case_amendments` with case ID, target trade ID, source document and extracted trade row, original values, revision numbers, SHA-256 and reason. Duplicate case/document/row links are rejected. An approved amendment is consumed and cannot be requested again; a new correction requires new evidence.
4. Operations requests `AMEND_CONFIRMATION` approval. The request captures the case result, rule version, original source hashes and revisions, amendment hash and source revision. A second authorized person reviews and decides.
5. Only after approval does the service copy normalized values into the target canonical broker row. It increments the target revision and creates field-by-field `TradeCorrection` rows. The target raw extraction and original document are retained. The case becomes `REVERIFICATION_PENDING`.
6. An authorized user starts mandatory reverification. The matcher loads current authoritative internal and broker rows, validates source review status, applies the active deterministic `RuleConfig`, checks identity and all comparable fields, and recomputes exact Decimal values and exposure. It does not reuse the old result's financial calculation.
7. A fully valid `MATCHED` result closes the exception. Any mismatch, invalid record, inconsistent supplied gross, missing pair, ambiguous identity or failed mandatory field leaves it `REVERIFICATION_FAILED` with exact remaining exposure and blocking conditions.

```mermaid
stateDiagram-v2
    [*] --> OPEN: deterministic result creates exception
    OPEN --> IN_PROGRESS: investigation begins
    IN_PROGRESS --> PENDING_APPROVAL: version-bound request
    PENDING_APPROVAL --> IN_PROGRESS: checker rejects
    PENDING_APPROVAL --> ACCEPTED_UNRESOLVED: risk acceptance approved
    PENDING_APPROVAL --> EXCLUDED: exclusion approved
    PENDING_APPROVAL --> REVERIFICATION_PENDING: correction approved
    REVERIFICATION_PENDING --> RESOLVED: all mandatory checks pass
    REVERIFICATION_PENDING --> REVERIFICATION_FAILED: any check fails
    REVERIFICATION_FAILED --> PENDING_APPROVAL: new corrective request
    RESOLVED --> CLOSED: explicit case/ticket closure
```

## Financial example

The deterministic matcher uses `Decimal`; for 200 shares at INR 1,500 and INR 1,505 it computes INR 300,000 and INR 301,000, leaving INR 1,000. Approval of an amendment at INR 1,502 does not change the case to reconciled. Fresh reverification reports INR 400 and `REVERIFICATION_FAILED`. A separately approved INR 1,500 amendment can pass with INR 0 only when all identity, validation and financial checks also pass.

An amendment with an incorrect trade reference, ISIN, side, currency, counterparty or date is rejected when linked. An incorrect or missing mandatory value that reaches comparison is a blocking condition. Zero gross alone is not enough.

## APIs and UI

- Upload: existing `POST /api/v1/documents/upload` and existing extraction/review pages.
- Link: `POST /api/v1/exceptions/{case_id}/amendments` with `document_id`, `source_trade_id` and `reason`.
- Review: approval request kind `AMEND_CONFIRMATION` with `payload.amendment_id`.
- Verify: `POST /api/v1/exceptions/{case_id}/reverify`.
- Exception detail shows source status, approval history, linked amendment rows, latest verification, remaining exposure and blockers. It exposes a Document Center path for uploading new evidence.
- Dashboard, reconciliation results and detailed CSV/XLSX/PDF exports carry workflow status and latest verified exposure separately from immutable batch status. The acceptance workbook's existing ten-column sheet remains compatible; its Detailed Results sheet carries the new lifecycle columns.

## Recovery and limitations

Approval/verification state and its audit entry commit transactionally. Browser refresh reads persisted case state. A failed verification can be repeated idempotently while its evidence versions remain unchanged; after an approved new change, it can be rerun. The operation is synchronous and has no durable queue. Redis/Celery crash recovery, Docker verification and original Playwright worker-backed journeys remain unverified because those Phase 10.1 dependencies are unavailable. No settlement-ready state is inferred.
