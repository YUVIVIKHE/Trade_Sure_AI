# Deployment

`docker-compose.yml` runs a single-host stack: `db`, `redis`, a one-off `migrate` job,
`api`, `worker`, `beat` (periodic stale-job recovery), and `web` (nginx, the only published port).

## Configure

```sh
cp .env.example .env
chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # SECRET_KEY
python3 -c "import secrets; print(secrets.token_hex(24))"       # POSTGRES_PASSWORD
```

- Set `CORS_ORIGINS` to the exact HTTPS address users will open.
- Keep `ENVIRONMENT=production` and `COOKIE_SECURE=true`. The API refuses to start in
  production with an insecure cookie, a wildcard origin or a short secret.
- Never commit `.env`. In a managed environment, inject these from a secrets manager.
- Use separate files, secrets and hosts for each environment.
- Compose passes through only the variables listed in `docker-compose.yml`. To change
  another setting, such as `MAX_UPLOAD_MB`, add it there.

## Start

```sh
docker compose up -d --build --wait
docker compose exec api python -m app.cli create-admin
curl -fsS http://localhost:8080/api/v1/auth/me     # expect 401: the API is reachable
docker compose exec api curl -fsS http://127.0.0.1:8000/health/ready
```

`seed-demo` is refused in production.

## TLS

The `web` container serves plain HTTP on port 8080. **Terminate TLS in front of it** (load
balancer or reverse proxy), and do not expose port 8080 to the network directly.

**Set the real client address when you add that proxy.** `web` replaces
`X-Forwarded-For` with the address it sees, so clients cannot spoof it. Behind a proxy,
that address is the proxy's, so all users would share one login rate limit (10 attempts a
minute) and audit entries would show the proxy. Add to `frontend/nginx.conf`, using your
proxy's network:

```nginx
set_real_ip_from 10.0.0.0/8;
real_ip_header X-Forwarded-For;
```

This was not tested with an external proxy.

## Upgrade and roll back

```sh
sh scripts/backup.sh
docker compose up -d --build --wait     # `migrate` applies Alembic migrations first
```

To roll back, restore the previous code and restore the backup taken above. Do not rely
on schema downgrades for a database holding real data.

## Backup and restore

```sh
sh scripts/backup.sh                          # writes backups/<UTC timestamp>/
sh scripts/restore.sh backups/<timestamp>     # asks you to type "restore"
```

- A backup holds the database and the original documents. Encrypt it and move it off
  the host.
- The two are taken one after the other. For an exact point in time, run
  `docker compose stop web api worker` first.
- Restore applies the database in one transaction. It unpacks files over the existing
  volume and does not delete files added after the backup.
- With S3 storage, the script backs up the database only. Use bucket versioning and
  replication for documents.
- Schedule backups yourself and rehearse a restore regularly.

## Operations

| Need | How |
|---|---|
| Logs | `docker compose logs -f api worker`. JSON lines with a correlation ID |
| Liveness, readiness | `/health/live`, `/health/ready` on the API container |
| Failed document or job | Retry from the Documents screen |
| Job stuck after a worker crash | It can be retried after `STALE_JOB_MINUTES` (20) |
| More OCR throughput | Raise `--concurrency` for `worker`, or add worker replicas |

No metrics or alerting are included. Monitor the health endpoints, disk usage of the
`pg` and `files` volumes, and `ERROR` log lines.

## CI

`.github/workflows/ci.yml` runs tests, builds and dependency audits; it does not deploy.
Phase 10 checked [run 51569701635](https://github.com/YUVIVIKHE/Trade_Sure_AI/actions/runs/51569701635)
at commit `aa9a996`: backend and frontend succeeded, images failed. Local Phase 10
changes have not run on GitHub. See [Docker verification](DOCKER_CI_VERIFICATION_REPORT.md).
