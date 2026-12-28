# API

The full schema is in [openapi.json](openapi.json). Outside production, interactive docs
are served at `/api/docs` on the API.

## Authentication

- `POST /api/v1/auth/login` returns a 15-minute access token and sets an HTTP-only
  refresh cookie. Send the token as `Authorization: Bearer <token>`.
- `POST /api/v1/auth/refresh` and `/logout` also need the header
  `X-Requested-With: tradesure`.
- Refresh tokens rotate on every use. Reusing an old one revokes the whole session.
- `GET /api/v1/auth/roles` returns the current identity's server-stored workspace grants.
- `POST /api/v1/auth/select-role` accepts a granted role name and changes the current login
  session's active workspace. The server reloads the grant for every protected request.
- Login responses include `user.roles` and `user.active_role`. The browser displays the
  granted choices after login and keeps the selected workspace through refresh.
- `PUT /api/v1/users/{id}/role-grants` replaces an account's operational workspace grants;
  only a user with `users:manage` can call it. Self-grants and operational `ADMIN` grants
  are rejected. Admin remains a separately controlled legacy identity.

Other application routes need a bearer token and the matching permission. Refresh
and logout use the refresh cookie and request verification header instead. Login and
the health checks do not require authentication. Development API documentation is public;
it is disabled in production.

The schema is generated from the current application and includes the existing
development-only `POST /api/v1/settings/clear-data` route. That route requires an
administrator, `users:manage`, and `{"confirm":"RESET"}`; production refuses it.
The Phase 12 schema contains 72 operations across 64 paths, including the role, lifecycle,
live activity, and work-queue endpoints. `openapi.json` is regenerated from the current app.

## Conventions

- Lists take `page` and `page_size` (at most 200) and return
  `{items, total, page, page_size}`.
- Money and quantities are **strings**, so no precision is lost.
- Errors are `{"error": {"code", "message", "details", "correlation_id"}}`.
- `POST /api/v1/reconciliation/batches` accepts an `Idempotency-Key` header (up to 40
  characters) so that a retried request does not create a second batch.

## Typical flow

1. `POST /api/v1/documents/upload` (multipart `file`, optional `doc_type` of
   `BROKER_CONFIRMATION` or `BANK_RECORD`)
2. Poll `GET /api/v1/documents/{id}` until it leaves `QUEUED` and `PROCESSING`
3. `POST /api/v1/reconciliation/batches` with `inbound_document_ids` and
   `outbound_document_ids`
4. `GET /api/v1/reconciliation/batches/{id}/results`
5. Open an exception's connected lifecycle at
   `GET /api/v1/workflow/results/{result_id}/lifecycle`.
6. Load persisted activity with `GET /api/v1/activity`; pass one `case_id`, `document_id`,
   or `batch_id` to scope the timeline. The frontend polls authenticated history every five
   seconds; Redis/Celery streaming is not required for this local view.
5. `GET /api/v1/reports/export?format=xlsx|csv|pdf`

## Controlled approvals and amendments

- Link an extracted broker row with `POST /api/v1/exceptions/{case_id}/amendments`.
  The body contains `document_id`, `source_trade_id` and a correction `reason`.
- Request `AMEND_CONFIRMATION` approval with `payload.amendment_id`; existing
  `AMEND_TRADE`, `ACCEPT_EXCEPTION` and `EXCLUDE_TRADE` kinds remain available.
- An independent user with `approvals:decide` approves or rejects. Approval of a
  correction returns the case to `REVERIFICATION_PENDING`, never directly to
  `RESOLVED`.
- Run `POST /api/v1/exceptions/{case_id}/reverify` with `recon:run`. The synchronous
  deterministic check resolves only when all identity, validation and financial
  checks pass. Partial corrections retain remaining exposure and
  `REVERIFICATION_FAILED` state.
- Approval responses and exception detail include the version-bound evidence,
  decision history and verification facts. Reports keep immutable original batch
  results and add current workflow fields to their detailed rows.

## Evidence Passports

The Evidence Passport is a server-side projection of saved source and workflow records.
It does not recalculate authoritative financial facts.

- `GET /api/v1/passports?search=&page=&page_size=` lists reconciliation results.
- `GET /api/v1/passports/{result_id}` returns the current evidence projection.
- `GET /api/v1/passports/{result_id}/snapshots` and
  `GET /api/v1/passports/{result_id}/snapshots/{snapshot_id}` read historical snapshots.
- `POST /api/v1/passports/{result_id}/snapshots` preserves an eligible finalized view.
- `POST /api/v1/passports/{result_id}/integrity-check` verifies available evidence and
  records the check in audit history.
- `GET /api/v1/passports/{result_id}/export?format=pdf|json|csv` returns an authorized
  report. Read requires `exceptions:read` and `documents:read`; snapshot and export also
  require `reports:export`.

See [Evidence Passport data contract](EVIDENCE_DATA_CONTRACT.md) for field semantics,
source provenance, integrity status and missing-data disclosures.

## Phase 16 — Settlement validation and explainable risk intelligence

Readiness (`READY` | `BLOCKED`) is reported separately from actual settlement
(`NOT_SETTLED` | `SETTLEMENT_PENDING` | `SETTLED` | `FAILED`).

- `GET/POST /api/v1/settlement/calendars` — list or create versioned market holiday calendars (draft).
- `POST /api/v1/settlement/calendars/{id}/approve` — maker-checker approval (`approvals:decide`, creator blocked).
- `POST /api/v1/settlement/calendars/{id}/archive` — archive a calendar version.
- `GET/POST /api/v1/settlement/instructions` — list or create versioned standing settlement instructions (SSI).
- `POST /api/v1/settlement/instructions/{id}/approve` — maker-checker SSI approval.
- `POST /api/v1/settlement/instructions/{id}/archive` — archive or mark an SSI expired.
- `POST /api/v1/settlement/results/{result_id}/assess` — run deterministic settlement validation and persist versioned assessment.
- `GET /api/v1/settlement/results/{result_id}` — latest assessment plus version history.
- `GET /api/v1/settlement/summary` — portfolio readiness summary including zero-difference-but-blocked count.
- `GET/PUT /api/v1/risk/config` — read or version explainable operational risk scoring weights.
- `POST /api/v1/risk/results/{result_id}/assess` — compute and persist explainable risk score (0–100 + factors).
- `GET /api/v1/risk/results/{result_id}` — latest score plus history.
- `GET /api/v1/risk/summary` and `GET /api/v1/risk/cases` — portfolio distribution and ranked risk queue.

## Phase 17 — Broker email automation

Outbound messages default to safe `sandbox` mode (`EMAIL_MODE=sandbox`) and require
independent maker-checker approval before dispatch.

- `GET /api/v1/broker-comms/status` — non-secret mail mode, SMTP/IMAP config status, allowlist, limits.
- `GET /api/v1/broker-comms/messages` and `GET /api/v1/broker-comms/messages/{id}` — unified inbox/outbox history.
- `POST /api/v1/broker-comms/outbound/draft` and `PATCH /api/v1/broker-comms/messages/{id}` — draft and edit broker queries.
- `POST /api/v1/broker-comms/messages/{id}/request-approval`, `/approve`, `/reject` — maker-checker approval gate.
- `POST /api/v1/broker-comms/messages/{id}/send` and `/retry` — single idempotent delivery with allowlist and bounded retries.
- `POST /api/v1/broker-comms/inbound/sandbox` and `/inbound/eml` — deduplicated inbound ingestion and case correlation.
- `POST /api/v1/broker-comms/inbound/poll` — poll configured IMAP mailbox (`503` if unconfigured).
- `POST /api/v1/broker-comms/messages/{id}/correlate` — manually correlate ambiguous/unmatched inbound messages.
- `POST /api/v1/broker-comms/messages/{id}/process-amendment` — extract attached confirmation and link amendment evidence without auto-approving.

## Phase 18 — Batch reconciliation and historical intelligence

- `POST /api/v1/reconciliation/batches` now accepts `matching_mode`: `"STANDARD"` (default) or `"GROUPED"` (partial fills/allocations matched strictly when all identity fields and totals agree).
- `POST /api/v1/batches/bulk-import` — multi-file persistent import job with deduplication, progress, partial failure tracking, idempotency, and optional auto-reconciliation.
- `GET /api/v1/batches/jobs`, `GET /api/v1/batches/jobs/{id}`, `/retry`, `/cancel`, and `POST /api/v1/batches/jobs/recover-stale`.
- `GET /api/v1/intelligence/brokers`, `GET /api/v1/intelligence/summary` — broker exception rates, open age, resolution time, recurring categories derived from stored records.
- `GET /api/v1/intelligence/cases/{case_id}/similar-resolutions` — approved historical resolutions surfaced as supporting evidence only (`automatic_proof: false`).

## AI provider status

- `GET /api/v1/ai/provider-status` — non-secret provider, agent mode (`local` | `live`), model, timeout/retry budgets, and embedding status.
