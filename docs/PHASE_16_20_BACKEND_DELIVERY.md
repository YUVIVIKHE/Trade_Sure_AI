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

## Executed Verification Results (Local Windows Environment)

| Check | Result |
|---|---|
| `python -m compileall` (`app`, `0009`, `tests`) | PASS (exit 0) |
| `docker compose config --quiet` | PASS (exit 0) |
| OpenAPI export ([openapi.json](openapi.json)) | PASS — **119 paths, 133 operations** |
| Anonymous `401` probe across `/api/v1/*` | PASS — **128 operations checked, 0 failures** |
| `pip-audit -r backend/requirements.lock --ignore-vuln CVE-2026-137940` | PASS — **No known vulnerabilities found, 1 ignored** |
| Synthetic benchmark (`python -m app.benchmark`) | PASS — **12/12 standard**, **3/3 grouped**, **0 false reconciliations**, **5.856 ms / 500 pairs (85,381.1 pairs/sec)**, calendar arithmetic verified |
| Pure unit tests (`test_engine.py`, `test_local_environment.py`, non-OCR) | PASS — **49 passed, 2 OCR-only deselected** |
| Pure unit tests (Phase 13/15/18/19 subset) | PASS — **8 passed** |
| Full Phase 16–19 E2E harness (isolated temp SQLite, `TestClient`, mocked SMTP/IMAP/LLM) | PASS — **`test_phase16`, `test_phase17`, `test_phase18`, `test_phase19` all passed** (`knowledge.search` PG `@@` operator stubbed only in temp SQLite harness) |
| Alembic `0009` PostgreSQL DDL compile (`upgrade()` + `downgrade()`) | PASS — **292 lines of PostgreSQL DDL compiled cleanly** |
| `reset.TABLES` FK coverage & Celery task registration | PASS — **0 missing FK tables**; all 6 Celery tasks + `recover-stale-jobs` beat schedule registered |
| Secret scan (`git grep` + `git log -p --all`) | PASS — **0 API keys detected in tracked files or Git history** |
| Frontend `npm.cmd test` (Vitest) | PASS — **`2 passed (2)` files, `17 passed (17)` tests** (`7.25s`) |
| Frontend `npm.cmd run build` (`tsc --noEmit && vite build`) | PASS — **3069 modules transformed, built in `803ms`** |
| Live AI provider probe (`ai.call_agent_model` via ignored `backend/.env`) | **Gemini (`gemini-3.5-flash-lite`): OK (`summary_len=82`)**; **OpenAI (`gpt-5.4-mini`): `AI_PROVIDER_ERROR` (`RateLimitError`)** |

## Not Executed Locally / Pending External Resources

- **Live PostgreSQL 17, Redis 7, Celery worker/beat, and Docker daemon**: PostgreSQL/Redis binaries were not installed and Docker Desktop engine (`dockerDesktopLinuxEngine`) was not running in this session. Trigger CI ([ci.yml](../.github/workflows/ci.yml)) or run `docker compose up -d --build --wait` + `pytest --cov=app --cov-fail-under=80` in a Docker-enabled environment to execute live `0001..0009` migrations, full PostgreSQL `test_api.py`–`test_phase19` suites, Redis/Celery worker dispatch, and image builds.
- **Tesseract OCR**: Not installed locally on Windows; the 2 scanned-PDF OCR tests remain deselected locally and execute inside Docker/CI.
- **Playwright browser E2E**: Requires the running Docker Compose stack (`db`, `redis`, `api`, `worker`, `web`).
- **Live external credentials**: Gemini (`gemini-3.5-flash-lite`) succeeded live; OpenAI (`gpt-5.4-mini`) returned `RateLimitError`. SMTP/IMAP sandbox credentials, S3 bucket, and cloud hosting credentials were not configured. Configure secrets exclusively via ignored `.env` or a secrets manager (never Git).
- **Pre-push security handover item**: Confirm revocation of the previously exposed OpenAI key noted in the Phase 15 handover document.
