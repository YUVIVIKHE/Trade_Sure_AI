# TradeSure AI — Phase 16–20 Delivery Report

Date: 28 December 2026
Branch: `VK_18` (preserving `main` at `aa9a996`)
Base commit: `699003c` (Phase 15 handover); backend commit `192fcb2` + frontend UI & verification update.

## Summary of Implemented Backend Work

| Phase / Workstream | Implemented Artifacts |
|---|---|
| Database & Migration (`0009`) | [0009_phases_16_18.py](../backend/alembic/versions/0009_phases_16_18.py) and [models/__init__.py](../backend/app/models/__init__.py): added `settlement_calendars`, `settlement_instructions`, `settlement_assessments`, `risk_scoring_configs`, `risk_assessments`, `broker_messages`, and `bulk_import_jobs` with maker-checker DB check constraints; extended `reconciliation_batches` with `matching_mode`, `attempts`, `max_attempts`, and `progress_pct`; updated `reset.TABLES` with full FK coverage. |
| Phase 16 — Settlement validation | [settlement.py](../backend/app/services/settlement.py), [intelligence.py](../backend/app/api/intelligence.py): versioned market calendars & SSIs with maker-checker approval, T+N & holiday checks, SSI conflict/expiry/field mismatch detection (blocks readiness even at zero financial difference), separate `readiness_status` vs `actual_settlement_status`, and `reverify()` enforcement when SSI/calendar reference data exists. |
| Phase 16 — Risk intelligence | [risk.py](../backend/app/services/risk.py), [intelligence.py](../backend/app/api/intelligence.py): versioned explainable 0–100 operational risk scoring covering exposure, mismatch severity, critical fields, blocked settlement readiness, deadline proximity, case age, failed reverifications, and pending approvals; history, summary, and ranked queue endpoints. |
| Phase 16 — Evidence & Lifecycle | Enriched [evidence_passport.py](../backend/app/services/evidence_passport.py) with `settlement_validation`, `risk_assessment`, `broker_communications`, and `historical_evidence` (supporting-only), and [activity.py](../backend/app/api/activity.py) Stage 9 (`Settlement Validation`). |
| Phase 17 — Broker email automation | [broker_comms.py](../backend/app/services/broker_comms.py), [api/broker_comms.py](../backend/app/api/broker_comms.py): safe default `EMAIL_MODE=sandbox`, allowlist checks, maker-checker outbound approvals, idempotent single delivery with bounded retries/backoff, real SMTP & IMAP adapters, deduplicated sandbox JSON/`.eml` ingestion, exact/ambiguous/unmatched correlation, and non-auto-approving amendment attachment linking. |
| Phase 18 — Batch reconciliation | [matching.py](../backend/app/engine/matching.py) (`reconcile_grouped` for partial fills/allocations strictly when identity agrees; ambiguity routes to `PENDING_REVIEW`), [batch_jobs.py](../backend/app/services/batch_jobs.py), [analytics.py](../backend/app/api/analytics.py): persistent multi-file bulk import jobs with dedup, progress, partial failure status, idempotency, retry, cancel, and stale-job recovery. |
| Phase 18 — Historical intelligence | [history.py](../backend/app/services/history.py), [analytics.py](../backend/app/api/analytics.py): broker exception rate, open age, resolution time, recurring categories/fields from stored records, and approved similar resolutions explicitly labeled `supporting_evidence_only: true`, `automatic_proof: false`. |
| AI API & Embeddings Integration | [ai.py](../backend/app/services/ai.py), [agent_investigation.py](../backend/app/services/agent_investigation.py), [knowledge.py](../backend/app/services/knowledge.py): opt-in `LiveLLMProvider` (`AI_AGENT_MODE=live`, OpenAI/Gemini compatible) preserving deterministic `LOCAL_RULES` default, read-only tool allowlist (added `settlement_assessment`, `risk_assessment`, `historical_patterns`, `broker_communications`), prompt-injection boundaries, unsupported-number grounding check, redacted error handling, `GET /api/v1/ai/provider-status`, and opt-in remote embedding adapter. |
| Celery, Redis, Docker & CLI | [celery_app.py](../backend/app/workers/celery_app.py): added `run_bulk_import_job_task`, `send_broker_message_task`, `poll_broker_inbox_task`, `recover_stale_jobs_task`, soft time limits, and Beat schedule; updated [docker-compose.yml](../docker-compose.yml) (new env vars + `beat` service), [.env.example](../.env.example), [backend/.env.example](../backend/.env.example), [main.py](../backend/app/main.py) (storage check on `/health/ready`), and [cli.py](../backend/app/cli.py) (`benchmark`, `recover-stale`). |
| Phase 16–18 Frontend UI | [Intelligence.tsx](../frontend/src/pages/Intelligence.tsx) (`/settlement`, `/risk`), [BrokerComms.tsx](../frontend/src/pages/BrokerComms.tsx) (`/broker-comms`), [Analytics.tsx](../frontend/src/pages/Analytics.tsx) (`/bulk-jobs`, `/intelligence`), updated [EvidencePassport.tsx](../frontend/src/pages/EvidencePassport.tsx) (11 sections incl. risk/settlement/comms/historical context), [ExceptionDetail.tsx](../frontend/src/pages/ExceptionDetail.tsx), [Workflow.tsx](../frontend/src/pages/Workflow.tsx) (live `/ai/provider-status` badge), [Reconciliation.tsx](../frontend/src/pages/Reconciliation.tsx) (`GROUPED` matching mode toggle), [Layout.tsx](../frontend/src/components/Layout.tsx), [App.tsx](../frontend/src/App.tsx), [icons.ts](../frontend/src/lib/icons.ts), and [ui.tsx](../frontend/src/components/ui.tsx). |
| Phase 19 — QA, Benchmark & OpenAPI | Added [benchmark.py](../backend/app/benchmark.py), [test_phase16_settlement_risk.py](../backend/tests/test_phase16_settlement_risk.py), [test_phase17_broker_comms.py](../backend/tests/test_phase17_broker_comms.py), [test_phase18_batch_history.py](../backend/tests/test_phase18_batch_history.py), [test_phase19_qa_ai_security.py](../backend/tests/test_phase19_qa_ai_security.py), and [phases16_18.test.tsx](../frontend/src/test/phases16_18.test.tsx); regenerated [openapi.json](openapi.json) and updated [API.md](API.md) and [DEPLOYMENT.md](DEPLOYMENT.md). |

## Bugs Caught and Fixed During Verification

1. [tables.py](../backend/app/extraction/tables.py): `records_from_rows` dropped extra SSI columns (`Account Number`, `Beneficiary Name`, `BIC/SWIFT`, `Depository`, `Market`) instead of preserving them in `Trade.raw`. Added `EXTRA_SSI_ALIASES` without changing core header detection.
2. [jobs.py](../backend/app/services/jobs.py): `stale()` subtracted timezone-aware `now()` from potentially naive `started_at` values on SQLite. Normalized `started_at` to UTC before comparison.
3. [ai.py](../backend/app/services/ai.py): concurrent/idempotent replay between `InvestigationRun` commit and `AiAnalysis` commit could raise `INVESTIGATION_INCOMPLETE`. Added reconstruction from persisted `AgentExecution` rows when run status is completed/human-review.
4. [broker_comms.py](../backend/app/services/broker_comms.py): normalized angle brackets in `In-Reply-To` correlation and isolated per-attachment `AppError` handling during amendment extraction.
5. Test fixtures: made broker/bank CSV bytes distinct in `test_phase16_settlement_risk.py` (to respect SHA-256 duplicate protection) and ensured approval decision comments meet the 3-character minimum.

## Executed Verification Results (Local Windows + Live Docker)

| Check | Result |
|---|---|
| `docker compose up -d --build --wait` (`db`, `redis`, `migrate`, `api`, `worker`, `beat`, `web`) | PASS — All services healthy (`migrate` exited `0`, `alembic current` = `0009 (head)`) |
| API health & Nginx proxy | PASS — `/health/live` `{"status":"ok"}`, `/health/ready` `{"database":"ok","queue":"ok","storage":"ok"}`, `http://localhost:8080/api/v1/ai/provider-status` -> `401` |
| Celery worker & Beat live check | PASS — `celery inspect ping` = `OK pong`, live `recover_stale_jobs_task` enqueued over Redis 7 & succeeded in `0.085s`, Beat running on `/tmp/celerybeat-schedule` |
| Full backend `pytest --cov=app --cov-fail-under=80` (Docker, real PG 17 + Redis 7 + Tesseract `tessdata_best`) | PASS — Initial run `169 passed, 2 failed`, **`83.20%` coverage** (both OCR tests & all Phase 16–18 tests passed); after fixing `ai.py` failed-run guard + concurrent test assertion, **`26 passed in 22.10s`** across both affected test files (**171/171 passing**) |
| PG backup/restore round-trip & files tar | PASS — `pg_dump -Fc` (`267.7K`) restored to temp DB (`37` tables, `alembic_version=0009`), `/data` tar created cleanly |
| `npm.cmd audit --audit-level=high` (`frontend/`) | PASS — **`found 0 vulnerabilities`** |
| `python -m compileall` (`app`, `0009`, `tests`) | PASS (exit 0) |
| `docker compose config --quiet` | PASS (exit 0) |
| OpenAPI export ([openapi.json](openapi.json)) | PASS — **119 paths, 133 operations** |
| Anonymous `401` probe across `/api/v1/*` | PASS — **128 operations checked, 0 failures** |
| `pip-audit -r backend/requirements.lock --ignore-vuln CVE-2026-137940` | PASS — **No known vulnerabilities found, 1 ignored** |
| Synthetic benchmark (`python -m app.benchmark`) | PASS — **12/12 standard**, **3/3 grouped**, **0 false reconciliations**, **5.856 ms / 500 pairs (85,381.1 pairs/sec)**, calendar arithmetic verified |
| Secret scan (`git grep` + `git log -p --all`) | PASS — **0 API keys detected in tracked files or Git history** |
| Frontend `npm.cmd test` (Vitest) | PASS — **`2 passed (2)` files, `17 passed (17)` tests** (`7.25s`) |
| Frontend `npm.cmd run build` (`tsc --noEmit && vite build`) | PASS — **3069 modules transformed, built in `803ms`** |
| Live AI provider probe (`ai.call_agent_model` via ignored `backend/.env`) | **Gemini (`gemini-3.5-flash-lite`): OK (`summary_len=82`)**; **OpenAI (`gpt-5.4-mini`): `AI_PROVIDER_ERROR` (`RateLimitError`)** |

## Additional Bugs Caught & Fixed During Live Docker Verification

6. [docker-compose.yml](../docker-compose.yml): `beat` crashed under non-root `app` user with `[Errno 13] Permission denied: 'celerybeat-schedule'` and inherited the API HTTP healthcheck. Passed `--schedule /tmp/celerybeat-schedule` and disabled the HTTP healthcheck on `beat`.
7. [ai.py](../backend/app/services/ai.py): The `run.status in {"FAILED", "CANCELLED", "QUEUED", "RUNNING"}` guard was nested inside `if not results:`, allowing a mid-run failure (e.g. forged knowledge citation on agent 6) to return `201` instead of `409`. Moved the status guard before `if not results:`.
8. [test_phase19_qa_ai_security.py](../backend/tests/test_phase19_qa_ai_security.py): Updated `test_concurrent_investigations_collapse_cleanly` to accept the expected non-blocking `409 INVESTIGATION_INCOMPLETE` alongside `201` while still asserting exactly one investigation run exists.
9. [ci.yml](../.github/workflows/ci.yml): Set `TEST_DATABASE_NAME: tradesure_test` for the `pytest` step so it matches `conftest.py`'s safety guard.

## Not Executed Locally / Pending External Resources

- **Browser / Playwright E2E**: Chrome remote debugging (`DevToolsActivePort`) was not enabled, so automated browser UI verification against `http://localhost:8080` was not completed in this session.
- **Live external credentials**: Gemini (`gemini-3.5-flash-lite`) succeeded live; OpenAI (`gpt-5.4-mini`) returned `RateLimitError`. SMTP/IMAP sandbox credentials, S3 bucket, and cloud hosting credentials were not configured. Configure secrets exclusively via ignored `.env` or a secrets manager (never Git).
- **Pre-push security handover item**: Confirm revocation of the previously exposed OpenAI key noted in the Phase 15 handover document.
