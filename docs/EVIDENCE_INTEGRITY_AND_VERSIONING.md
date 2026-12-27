# Evidence Integrity and Versioning

## Manifest

The service canonicalizes JSON with sorted keys and compact separators, then calculates SHA-256. A manifest references source document hashes, internal and broker snapshots, result evidence, investigation evidence hashes, cited source versions/chunks, approval evidence, amendments, reverification history, audit IDs, and workflow event IDs. Result/snapshot records are hashed as stored values; this is not an independent signature of the database.

For local storage, the service reads source bytes and compares their SHA-256 with the persisted upload hash. For non-local storage, it returns `NOT_INDEPENDENTLY_VERIFIED` without an object-store request. Missing source material is `MISSING`; unequal actual and expected hashes are `MISMATCH`. A status describes available checks only and does not prove custody or notarization.

Reconciliation and investigation projections are separately checksummed into the manifest, but their source tables do not store an independent expected hash for this projection. Their checks are therefore `NOT_INDEPENDENTLY_VERIFIED`, even though a manifest digest is available.

## Finalized snapshots

`evidence_passport_snapshots` stores a versioned JSON payload, manifest, schema version, outcome, creator, and SHA-256 for both payload and manifest. The PostgreSQL migration installs a database trigger rejecting UPDATE and DELETE. Snapshot generation is limited to matched results or finalized case states (`RESOLVED`, `CLOSED`, `EXCLUDED`, `ACCEPTED_UNRESOLVED`). An identical source manifest returns the existing snapshot. A changed finalized source creates a later version. Snapshot integrity compares both stored hashes; it cannot defend against an actor who can rewrite the database and hash columns together.

On SQLite, the PostgreSQL trigger is not installed. The application exposes no snapshot update/delete route; SQLite is not a production-grade immutability boundary.

## Historical claims and omissions

- Original documents remain the source; corrections and amendments are additional history.
- Knowledge citations retain the cited version and are marked current or historical based on current approved version.
- Approval-time active workspace is not persisted by the current approval model; shown as not recorded.
- The source model does not provide version families for uploaded trade documents.
- No blockchain, external timestamp authority, digital signature, or tamper-proof storage is implemented.
- Settlement readiness is represented from recorded reverification blockers; no independent settlement acknowledgment is modeled.
- External object-store bytes are not independently checked by passive projection or this local verification path.
