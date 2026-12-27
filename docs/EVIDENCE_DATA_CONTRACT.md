# Evidence Passport Data Contract

Schema version: `2.0`. Route prefix: `/api/v1/passports`.

## Identity and status

Identity comes from the persisted reconciliation result and source snapshots: result/case/batch IDs, trade reference, security, ISIN, side, currency, broker, and dates. Missing source values are `null` or listed in `identity.missing_fields`. `summary.reconciliation_status` is the immutable original reconciliation result status; `workflow_status` is the current case status; `final_outcome` distinguishes `RECONCILED`, `ACCEPTED_UNRESOLVED`, and other current workflow states. Settlement status is `not_recorded` where no authoritative settlement subsystem record exists.

## Evidence sections

| Section | Source of truth | Representation |
|---|---|---|
| `documents` | Document, processing jobs, trades | File SHA-256, type/status, extraction method, page/row provenance, source trade rows, download/preview references |
| `extraction_field_evidence` | Trade raw values and TradeCorrection | Original extracted, currently reviewed value, confidence, page/row, correction reason/actor/time |
| `trade_comparison` | Result snapshots and Batch | Saved internal/broker values, stored differences, match status, rule and engine versions, candidate references |
| `financial_evidence` | Result exposure and snapshots; case reverification | Exact saved gross/price/quantity/fees/taxes/net values and discrepancy strings; no browser arithmetic |
| `investigations` | InvestigationRun and AgentExecution | Actual run mode/status, agent status, evidence hash, facts, hypotheses, missing evidence, warnings, tool summaries |
| `knowledge_citations` | Persisted agent result citation | Document/version/chunk/location/excerpt, retrieval mode, current/historical status, source integrity |
| `approvals` | Approval payload and decision | Requester/decider, status/comment, saved reviewed evidence, current staleness check, role history explicitly not recorded |
| `amendments` | Amendment and evidence snapshot | Source/target/document IDs, link-time values/revisions, changes, current target values |
| `reverification` | Case reverification JSON | Each stored attempt, exposure, result status, blocking conditions, version references |
| `timeline`, `audit_references` | WorkflowEvent, CaseEvent, AuditLog | Timestamped source event/audit identifiers and actor when stored |
| `evidence_integrity` | Stored bytes and canonical source projections | Per-item status and manifest SHA-256 |

Decimal facts are emitted as strings from persisted exact-decimal values. Missing values are not inferred. `related_trade_ids` are labeled ambiguous candidates, not rejected candidates. Source documents do not currently have a version-family field; the passport displays `not recorded by source system` instead of inventing versions.

## API summary

- `GET /passports?search=&page=&page_size=`: paged saved-result inventory.
- `GET /passports/{result_id}`: current mutable projection.
- `GET /passports/{result_id}/snapshots`: append-only snapshots.
- `GET /passports/{result_id}/snapshots/{snapshot_id}`: snapshot payload and current stored checksums.
- `POST /passports/{result_id}/snapshots`: finalize an eligible result/case; same manifest is idempotent.
- `POST /passports/{result_id}/integrity-check`: run and audit a current-source integrity check.
- `GET /passports/{result_id}/export?format=pdf|json|csv`: authorized report bytes.

## Export behavior

JSON is canonical UTF-8 JSON. CSV contains a concise summary with spreadsheet formula-prefix escaping. PDF is a concise report generated from the same projection. Exports do not recompute matching or financial values. Every export is authorized and audited.
