#!/bin/sh
# Usage: scripts/restore.sh backups/<timestamp>   REPLACES the current database and files.
set -eu
src=${1:?backup directory}
printf 'This REPLACES all current data with %s. Type "restore" to continue: ' "$src"
read -r answer
[ "$answer" = restore ] || exit 1
docker compose stop api worker web
docker compose exec -T db pg_restore -U tradesure -d tradesure --clean --if-exists --no-owner --single-transaction < "$src/db.dump"
docker compose run --rm --no-deps -T api tar -C /data -xzf - < "$src/files.tar.gz"
docker compose up -d
