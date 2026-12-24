#!/bin/sh
# Database and original documents, together. Run from the project root with the stack up.
set -eu
out="backups/$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$out"
docker compose exec -T db pg_dump -U tradesure -Fc tradesure > "$out/db.dump"
docker compose run --rm --no-deps -T api tar -C /data -czf - . > "$out/files.tar.gz"
echo "Backup written to $out (encrypt it before moving it off this host)"
