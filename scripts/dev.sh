#!/bin/sh
# Starts a private PostgreSQL and Redis under .devdata, then the API, worker and web app.
set -eu
cd "$(dirname "$0")/.."
PGBIN=$(dirname "$(readlink -f "$(command -v pg_ctl)")")
mkdir -p .devdata
[ -d .devdata/pg ] || "$PGBIN/initdb" -D .devdata/pg -U tradesure --auth=trust >/dev/null
"$PGBIN/pg_ctl" -D .devdata/pg status >/dev/null || \
  "$PGBIN/pg_ctl" -D .devdata/pg -o "-p 55432 -k /tmp -c listen_addresses=127.0.0.1" -l .devdata/pg.log -w start
"$PGBIN/createdb" -h 127.0.0.1 -p 55432 -U tradesure tradesure 2>/dev/null || true
redis-cli -p 56379 ping >/dev/null 2>&1 || \
  redis-server --port 56379 --bind 127.0.0.1 --daemonize yes --dir "$PWD/.devdata" --save ""
cd backend
[ -f .env ] || { echo "Create backend/.env from .env.example first"; exit 1; }
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli init
.venv/bin/celery -A app.workers.celery_app worker --concurrency 2 -l warning & WORKER=$!
.venv/bin/uvicorn app.main:app --port 8000 & API=$!
trap 'kill $WORKER $API 2>/dev/null' EXIT INT TERM
cd ../frontend && npm run dev
