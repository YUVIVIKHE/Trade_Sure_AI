# TradeSure AI

Reconciles broker trade confirmations (inbound) against the bank's own trade records
(outbound). It extracts trades from PDF, scanned PDF, XLSX, XLS, CSV and DOCX files,
matches them with deterministic rules, and tracks every exception through assignment,
tickets, email drafts, maker-checker approval, reporting and audit.

**Matching never depends on AI.** The optional AI assistant only explains exceptions. It
cannot change a trade, approve anything or settle anything.

This system has **not** been certified for production use. Read
[Before production](#before-production).

## Layout

| Path | Contents |
|---|---|
| `backend/app/engine` | Normalisation and matching. Pure Python, `Decimal` only, no database or web code |
| `backend/app/extraction` | File readers, table and header mapping, OCR |
| `backend/app/services` | Documents, reconciliation, workflow, approvals, reports, AI, email, audit |
| `backend/app/api` | REST API under `/api/v1` |
| `backend/app/workers` | Celery background jobs |
| `frontend/src` | React and TypeScript web app |
| `docs` | [Deployment](docs/DEPLOYMENT.md), [API](docs/API.md), [OpenAPI schema](docs/openapi.json) |

It is a modular monolith: one API, one worker, PostgreSQL, Redis, and local or
S3-compatible file storage.

## Run with Docker

```sh
cp .env.example .env        # set SECRET_KEY and POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec api python -m app.cli create-admin
```

Open <http://localhost:8080>. Passwords need at least 12 characters. See
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) before exposing it to anyone else.

## Run for development

For Windows configuration, portable OCR, supported Redis/Celery options and the
remaining Docker prerequisites, read [Local environment setup](docs/LOCAL_ENVIRONMENT_SETUP.md).
The [Phase 10.1 report](docs/phase-reports/PHASE_10_1_COMPLETION_REPORT.md) records the
latest local verification separately from the historical results below.

Needs Python 3.12, Node 24 or newer, PostgreSQL 17, Redis and Tesseract
(`brew install postgresql@17 redis tesseract`). `pg_ctl`, `redis-server` and `redis-cli`
must be on `PATH`.

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock -r requirements-dev.txt
cp .env.example .env        # set SECRET_KEY
mkdir -p tessdata
curl -sSfL -o tessdata/eng.traineddata \
  https://github.com/tesseract-ocr/tessdata_best/raw/4.1.0/eng.traineddata
cd ../frontend && npm ci && cd ..
sh scripts/dev.sh           # web on :5173, API on :8000, API docs on :8000/api/docs
```

The `tessdata_best` model is the one the Docker image pins by checksum. OCR uses it to
cross-check what the system Tesseract reads.

Demo users for development only (refused when `ENVIRONMENT=production`):

```sh
cd backend && DEMO_PASSWORD='choose-12-or-more' .venv/bin/python -m app.cli seed-demo
```

This creates `admin@`, `operations@`, `approver@` and `auditor@tradesure.example`.

## Using it

1. **Upload** broker files and bank files. If the type is unclear from the content, you
   are asked to choose it.
2. **Review** any fields OCR was unsure of. They are never matched silently.
3. **Run a reconciliation** over the chosen documents.
4. **Work the exceptions:** assign, comment, raise a ticket, draft an email. Emails are
   sent only when a user confirms.
5. **Approve:** a second person accepts an exception, amends a trade or excludes it.
   Nobody can decide their own request.
6. **Export** to Excel, CSV or PDF.

| Role | Can |
|---|---|
| Admin | Everything, including users, brokers, rules and knowledge documents |
| Operations | Upload, correct, reconcile, work exceptions, send email, request approval |
| Approver | Read and decide approvals |
| Auditor | Read, export and view the audit log. Always read-only |

## Rules and defaults

From the acceptance workbook: ISIN, side, currency, quantity, dates and counterparty
must match exactly; price has a tolerance of 0.01; ISIN, side and currency mismatches
are High priority; a value difference of INR 50,000 or more is High; a second copy of a
trade is a Duplicate.

**Demonstration values, to be replaced with approved business values:**

| Setting | Default | Where |
|---|---|---|
| Risk score points | see `rules.py` | Rules screen |
| Ticket due dates | High 1 day, Medium 3, Low 5 | `services/workflow.py` |
| OCR review threshold | 75 | `OCR_CONFIDENCE_THRESHOLD` |
| Login lockout | 5 failures, 15 minutes | `services/auth.py` |

Behaviour worth knowing:

- Conflicting duplicates are put on **Pending Review**. No candidate is picked.
- A matched pair whose value does not equal quantity × price is also Pending Review.
- Exposure is the difference in quantity × price. Across currencies it is shown as "Not
  comparable"; the workbook-style export writes 0 there, as the workbook does.
- Before a record's first reconciliation, an Operations user can correct it without a
  second approval. The change is audited and the original is kept. Afterwards, amendments
  need approval.

## Start over (development only)

An administrator can use **Settings → Clear all data** to delete uploaded files, trades,
runs, exceptions, workflow records and the audit log, keeping users, brokers, rules and
policy documents. It is refused when `ENVIRONMENT=production`.

## Optional integrations

All are off until configured. See `.env.example`.

- **AI investigation:** the seven-agent `LOCAL_RULES` mode works without an external API
  key and does not send trade data to a model provider. The legacy OpenAI/Gemini adapter
  settings are optional compatibility configuration; live provider execution is not part
  of the currently enabled investigation path. See
  [provider integration handover](docs/AI_PROVIDER_INTEGRATION_HANDOVER.md).
- **Email:** `SMTP_*`.
- **S3 storage:** `STORAGE_BACKEND=s3` and `S3_*`.

## Tests

The backend and end-to-end tests need the PostgreSQL and Redis that `scripts/dev.sh`
starts, and databases named `tradesure_test` and `tradesure_e2e`:

```sh
createdb -h 127.0.0.1 -p 55432 -U tradesure tradesure_test
createdb -h 127.0.0.1 -p 55432 -U tradesure tradesure_e2e

cd backend  && .venv/bin/python -m pytest --cov=app
cd frontend && npm test && npm run build
cd frontend && npx playwright install chromium && npm run e2e
```

Results on 24 December 2026:

| Check | Result |
|---|---|
| Backend tests | 59 passed, 86% line coverage (`cli.py` is not covered) |
| Frontend unit tests | 7 passed. This is a thin layer |
| Browser end-to-end | 2 passed |
| Engine and OCR tests inside the Linux image | 39 passed (run before the XLS case was added) |
| Docker stack smoke test | Upload, OCR, reconciliation and all three exports worked |
| Backup and restore | Row counts and file checksums identical after restore |
| `npm audit` | 0 vulnerabilities |
| `pip-audit` | 1: Pillow 13.0.0, CVE-2026-137940 (see below) |

The acceptance tests compare results against `Expected_Results.xlsx`. For XLSX, XLS, CSV,
PDF and DOCX inputs they match as extracted. For the scanned PDFs they match **after the
flagged fields have been reviewed**.

The Pillow advisory is a crash in `ImageMath` divide and modulo, which this application
does not call. No fixed version was listed. CI ignores that one ID; remove the exception
when a fix ships.

## Not verified

- No DAST scan. HawkScan was not installed and had no API key. A manual probe of access
  control, CORS, headers, malformed input and login throttling is not a substitute.
- No penetration test and no load or performance test.
- AI, SMTP and S3 were tested only against fakes, never the real services.
- Phase 10 checked [the current GitHub run](https://github.com/YUVIVIKHE/Trade_Sure_AI/actions/runs/51569701635): backend and frontend passed; the Docker images job failed. Local changes have not been pushed or checked by GitHub CI.

## Known limitations

The independent [Phase 10 audit](docs/phase-reports/PHASE_10_COMPLETION_REPORT.md)
records current verification, fixes, screenshots and remaining blockers. Approval of an
amendment currently resolves its case without fresh reconciliation; that lifecycle
correction is reserved for Phase 11. A resolved case does not prove settlement readiness.

- **OCR was tuned on two sample pages.** Expect different accuracy on other layouts,
  fonts and scan quality. Test with your own documents. The borderless-table fallback and
  multi-page scans are untested.
- Knowledge search is PostgreSQL full-text search, not semantic retrieval.
- JSON, XML, EML, SWIFT and image uploads are not supported.
- No multi-tenancy, no data retention policy, no monitoring or alerting beyond health
  checks and structured logs.
- A job that keeps failing is marked Failed and can be retried. There is no separate
  dead-letter queue.

## Before production

1. Replace the demonstration values above with approved business rules.
2. Validate OCR on a representative set of your own scans.
3. Run a DAST scan and an independent security review.
4. Load test with realistic volumes.
5. Put TLS in front, and follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
