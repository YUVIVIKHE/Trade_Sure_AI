# Local environment setup — Windows and supported Linux stack

Last verified: 27 December 2026. **The local environment is still BLOCKED for complete acceptance**: real Redis/Celery, the original Playwright test bodies and Docker runtime/build verification need user-assisted Linux/container setup. OCR, backend regression, frontend build and supplemental browser verification now pass. No external provider key, paid service or cloud deployment is required.

## Current machine inventory

| Component | Observed state |
|---|---|
| Repository | Existing `main` at `aa9a996`; Phase 10 changes retained and unstaged |
| Windows | Registry reports build 22000 / 21H2 and Home Single Language; no OS settings changed |
| Node / npm | 24.17.0 / 11.13.0 |
| Python | 3.14.6 in existing `backend/.venv`; Python 3.11 also installed; project CI targets 3.12 |
| PostgreSQL | 18.1; existing workspace cluster at `.data/phase10/pg`, loopback port 55432. System PostgreSQL service was not touched |
| Tesseract | Workspace-only 5.5.6.20261219; not added to system/user PATH; English and OSD available |
| FastAPI / SQLAlchemy / Alembic / Celery | Existing locked 0.168.4 / 2.1.10 / 1.20.1 / 5.7.0; `pip check` passes |
| Redis | No server/CLI found, loopback 56379 unavailable; real client PING failed |
| Docker / Compose | No executable, Desktop install or alternative Podman runtime found |
| WSL | `wsl.exe` is present but runtime unavailable: `--status` exits 50, `--list --verbose` exits 1 and prints installation help; no registered distribution found |
| Browser | Playwright 1.66.1 and existing Chromium cache work; supplemental audit executed with Chromium |
| GitHub | Public run status accessible; failed-job logs return 403 without authenticated access |

Use existing locks; no dependency versions were upgraded in Phase 10.1. Python dev requirements remain minimum-version ranges. Docker/Linux remains the supported full stack: [Celery does not support Windows](https://docs.celeryq.dev/en/latest/faq.html#windows), and [Redis documents WSL2 for Windows](https://redis.io/docs/latest/operate/oss_and_stack/install/install-redis/install-redis-on-windows/).

## OCR: workspace-only setup actually verified

Tesseract was downloaded from the official project's release, following the [official installation documentation](https://github.com/tesseract-ocr/tessdoc/blob/main/Installation.md#windows) → UB Mannheim → [maintainer download page](https://github.com/stweil/tesseract/wiki). The installer was **not run**. Existing 7-Zip extracted it into a new ignored directory. No registry, PATH, Windows feature, service or administrator-level installation was changed.

| Artifact | Location / verification |
|---|---|
| Binary | `.data/tools/tesseract-5.5.6/tesseract.exe` |
| Installer | Official release `5.5.6`, asset `tesseract-ocr-w64-setup-5.5.6.20261219.exe`, 20,531,742 bytes |
| Package trust evidence | Authenticode reports NotSigned; downloaded SHA256 equals the official GitHub release asset digest: `094084a2c183be3b2d834ae5e15a942ebb85695ea164b1364e50d650c931d7e8` |
| Standard languages | `.data/tools/tesseract-5.5.6/tessdata/eng.traineddata` and `osd.traineddata`, downloaded from official `tessdata_fast` tag `4.1.0` |
| Best English cross-check | Existing pinned Phase 10 model retained; copied without overwriting user files to canonical ignored `backend/tessdata/eng.traineddata` |
| Best model checksum | `8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba`, same as backend Dockerfile |

The models and executables are local artifacts, not committed application dependencies. A system installation is optional; any administrator/system-level installation or PATH modification requires explicit user approval.

From the repository root, configure only the current PowerShell process:

```powershell
$env:TESSERACT_CMD=(Resolve-Path .data/tools/tesseract-5.5.6/tesseract.exe).Path
$env:TESSDATA_PREFIX=(Resolve-Path .data/tools/tesseract-5.5.6/tessdata).Path
$env:TESSDATA_BEST_DIR=(Resolve-Path backend/tessdata).Path
& $env:TESSERACT_CMD --version
& $env:TESSERACT_CMD --list-langs
```

Alternatively set `TESSERACT_CMD`, `TESSDATA_PREFIX` and `TESSDATA_BEST_DIR` in ignored `backend/.env` when launching from `backend/`. Settings are applied at both API and worker startup. The executable defaults to `tesseract` on PATH, and the best model defaults to `backend/tessdata`; no machine-specific executable path is hardcoded. For standalone extraction/pytest, export these variables in the shell as above.

`TESSDATA_PREFIX` must point to the directory containing standard `eng` and `osd` data. `TESSDATA_BEST_DIR` selects the independent accurate-English cross-check. Keep both models: replacing all readings with a single model is not equivalent verification.

The first configured OCR run exposed a Windows issue in pytesseract's string argument splitting: quoted `--tessdata-dir` became a literal quoted directory. The Windows cross-check now invokes the binary with a subprocess argument list and requests TSV with `tessedit_create_tsv=1`, so a best-model directory needs no extra `configs/tsv` file. Voting, confidence threshold, fixtures and test assertions remain unchanged. Both original OCR tests pass. API extraction produced 12/11 rows, 7 clean rows per side, and every erroneous field was flagged; flagged rows still require review.

## Database isolation and local audit services

Phase 10.1 created only `phase10_1_test`, `phase10_1_dev` and `phase10_1_e2e` in the already verified workspace cluster. Prior `phase10_test`, `phase10_dev` and the system PostgreSQL instance were retained. Backend test fixtures reset only `phase10_1_test`; the original E2E startup never reset its DB because its Redis preflight failed.

Current audit URLs:

- Production frontend build served by Vite preview: `http://127.0.0.1:4174/`
- Isolated API: `http://127.0.0.1:8012/api/v1`
- API docs: `http://127.0.0.1:8012/api/docs`
- Liveness: `http://127.0.0.1:8012/health/live` → 200
- Readiness: `http://127.0.0.1:8012/health/ready` → 503, DB ok / Redis unavailable

The existing Phase 10 services on :5173/:8000 were not replaced. A second Vite dev server encountered Vite's existing-project command lock; the audit used the already-built production frontend in preview mode on :4174, with `API_URL=http://127.0.0.1:8012`. No command lock or security check was disabled.

The isolated audit API explicitly uses `ENVIRONMENT=testing`, `TASKS_EAGER=true`, loopback-only HTTP, secure-cookie override for that HTTP test origin and storage under `.data/phase10_1/storage`. This is **not real background-worker verification**. In ordinary development use `TASKS_EAGER=false`; without Redis jobs cannot be processed. Optional AI/SMTP keys/hosts were empty. Synthetic seed credentials and signing material are not printed in reports.

Liveness means the application responds. Current readiness checks PostgreSQL and Redis only. It does not test storage permissions or Celery worker availability. Local file writes/downloads/fingerprints and processing-stage persistence were checked separately; actual worker health remains unverified. No readiness condition was removed or changed to obtain a 200.

## User-assisted Docker/WSL installation boundary

These operations were **not attempted** because they require OS/user involvement and may need administrator rights or a reboot. Approval is required before making those changes.

1. Check Windows support and hardware virtualization against [Docker's current Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/). The observed build 22000 is older than the documented current Windows 11 minimum build 22631. Use a supported Windows version; do not force an unsupported installer.
2. With approval, enable/install WSL2 using [Microsoft's WSL instructions](https://learn.microsoft.com/en-us/windows/wsl/install). An administrator may need `wsl --install -d Ubuntu` and a reboot. Verify `wsl --version` and `wsl --list --verbose`; the chosen distribution must report version 2.
3. Install/start Docker Desktop from Docker's official source using Linux containers and WSL2 integration. Verify both `docker version` client/server and `docker compose version`. A `docker.exe` client without a running engine is insufficient.
4. Alternatively use the repository from a supported Linux/WSL environment with Python 3.12, Node 24, PostgreSQL 17, real Redis and Tesseract. Do not reuse the Windows virtual environment in Linux; create a separate venv and select it with `E2E_PYTHON` for browser testing.

Do not install an obsolete unofficial native Redis Windows port or label Windows prefork Celery as supported. The original E2E launcher offers real `--pool solo` on Windows only as an explicitly experimental local test fallback; it is not a substitute for supported Linux verification, and it still requires an actual Redis server.

## Verification commands once Docker is available

Use an **isolated Compose project** and a new ignored `.env.phase10_1` file, never an existing important database/volume. Copy `.env.example`, set a generated >=32-character secret and alphanumeric PostgreSQL password, and use development-only HTTP settings (`ENVIRONMENT=development`, `COOKIE_SECURE=false`, `CORS_ORIGINS=http://localhost:8081`, `WEB_PORT=8081`). Keep optional integrations blank. Never use those HTTP settings for production.

```powershell
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 config --quiet
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 build api web
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 up -d --build --wait
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 ps
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 exec db pg_isready -U tradesure
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 exec redis redis-cli ping
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 exec worker celery -A app.workers.celery_app inspect ping --timeout 5
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 exec api curl -fsS http://127.0.0.1:8000/health/ready
docker compose --env-file .env.phase10_1 -p tradesure_phase10_1 exec worker tesseract --version
```

These are **pending instructions, not executed passes**. Then upload the existing scanned fixtures, run a real reconciliation job, test failed-job/retry and worker restart with queued work, confirm originals/records after restart, and test Nginx/frontend/API access. Do not run `down -v`, reset or restore against existing important data. Local Docker success would not establish remote CI success.

## Backend/frontend and browser commands

For the verified disposable database and shell OCR variables:

```powershell
# backend/
$env:TEST_DATABASE_URL='postgresql+psycopg://tradesure@127.0.0.1:55432/phase10_1_test'
.venv/Scripts/python.exe -m pytest --cov=app --cov-fail-under=80

# frontend/
npm.cmd test
npm.cmd run build
npm.cmd run e2e -- --list
$env:E2E_DATABASE_URL='postgresql+psycopg://tradesure@127.0.0.1:55432/phase10_1_e2e'
$env:E2E_REDIS_URL='redis://127.0.0.1:56379/5'
npm.cmd run e2e
```

The original suite discovers 3 cases. `scripts/e2e-server.mjs` selects `.venv/Scripts/python.exe` or `.venv/bin/python`, launches initialization/API/real worker without Unix shell syntax, supervises its child processes and honors `E2E_PYTHON`. `ENVIRONMENT=testing` and `TASKS_EAGER=false` are explicit. Reset rejects non-`*_e2e` targets, non-testing environments and Redis DB 0; it verifies Redis **before modifying PostgreSQL**. Redis logical DB 5 must be dedicated to these tests. Do not point it at a shared queue.

With current missing Redis, `npm run e2e` fails cleanly before any test body runs. It does not fall back to eager tasks or fake success. No original browser assertion was removed. The supplemental audit can independently run against an already-running isolated test API and preview with an explicitly supplied synthetic password:

```powershell
# root; PHASE10_PASSWORD must already hold the isolated seed password
$env:PHASE10_WEB_URL='http://127.0.0.1:4174'
$env:PHASE10_API_URL='http://127.0.0.1:8012'
$env:PHASE10_OUTPUT_DIR='.data/phase10_1'
$env:PHASE10_EVIDENCE_DIR='docs/phase-reports/phase10_1-evidence'
node scripts/phase10_browser_audit.mjs
```

Separate output paths preserve Phase 10 evidence. The clean-journey locator now waits for the Reconciliation heading and targets the checkbox role, avoiding a race with the prior upload-progress control. Final audit: 69 passed / 0 failed.

## Pillow advisory

Installed/pinned Pillow is 13.0.0, affected by CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9. [Upstream advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) advertises 13.1.0 as patched. Independently queried PyPI currently reports latest 13.0.0 and returns 404 for `pillow/13.1.0/json`; pip-audit lists no fixed version. A usable fixed release was not available, so no speculative upgrade or new suppression was applied. Recheck publishing before upgrading within the existing compatible stack.

No application ImageMath division/modulo call was found. That limits the known direct trigger but is not a security certification. Keep inputs fictional, restrict untrusted document handling and avoid adding ImageMath evaluation while the advisory remains. All advisory findings remain visible in the security/test reports.
