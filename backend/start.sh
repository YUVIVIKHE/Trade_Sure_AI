#!/bin/sh
set -eu
alembic upgrade head
python -m app.cli init
if [ -n "${DEMO_PASSWORD:-}" ]; then
  python -m app.cli seed-demo
  python -m app.cli seed-knowledge-demo
fi
exec gunicorn app.main:app -k uvicorn.workers.UvicornWorker -w 1 -b "0.0.0.0:${PORT:-8000}" --forwarded-allow-ips "*" --timeout 120
