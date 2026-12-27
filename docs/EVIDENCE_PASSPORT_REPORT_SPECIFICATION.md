# Evidence Passport Report Specification

PDF, JSON, and CSV are generated from the same authorized server-side projection. Reconciliation results and financial snapshots are the source; the browser and exporter do not recalculate totals or discrepancy. Exact amounts remain decimal strings. Reports show the original result separately from later reverification and amendments.

## Required disclosure

Reports show current workflow outcome, original reconciliation status, settlement readiness, provenance and confidence, source-document integrity status, saved approval evidence, amendment history, reverification history, actual AI execution modes and citation version status. They label absent provenance as not recorded and distinguish accepted unresolved from reconciled.

## Formats

| Format | Content |
|---|---|
| JSON | Full canonical projection, manifest, all available evidence/history, disclosure fields |
| CSV | Stable summary fields, discrepancy, outcome, integrity status and manifest hash; formula-leading values prefixed safely |
| PDF | Human-readable summary and integrity reference generated from the server projection |

Export requires `reports:export` plus passport read permissions and writes an audit event. Snapshot generation also requires export permission and a finalized workflow outcome. No report is represented as a settlement instruction or independent attestation.
