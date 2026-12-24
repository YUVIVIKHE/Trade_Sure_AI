# API

The full schema is in [openapi.json](openapi.json). Outside production, interactive docs
are served at `/api/docs` on the API.

## Authentication

- `POST /api/v1/auth/login` returns a 15-minute access token and sets an HTTP-only
  refresh cookie. Send the token as `Authorization: Bearer <token>`.
- `POST /api/v1/auth/refresh` and `/logout` also need the header
  `X-Requested-With: tradesure`.
- Refresh tokens rotate on every use. Reusing an old one revokes the whole session.

Every other route needs a token and the matching permission. Only login and the health
checks are open.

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
5. `GET /api/v1/reports/export?format=xlsx|csv|pdf`
