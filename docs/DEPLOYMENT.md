# Deployment (Section 10)

Single-host production deployment: Docker Compose for the app, Caddy for HTTPS,
Cloudflare R2 (or any S3 store) for photographs and documents, Sentry for errors.
Nothing here has been run against a real public host yet — work through the steps
and check each one.

```
internet ──HTTPS──▶ caddy ──▶ web ──(private)──▶ api ──▶ postgres / redis
                      │                   │
                      └──/webhooks/*──────┘        └──▶ R2 (S3, private buckets)
```

Caddy is the only service with published ports. PostgreSQL, Redis, the API, the
workers and the web app stay on the Compose network. WhatsApp webhooks go
straight to the API; everything else goes to web, which proxies `/api/v1/*` to
the API internally (see `deploy/Caddyfile`).

## 1. Host and DNS

- A Linux host with Docker Compose v2, outbound internet, and ports 80/443 open.
- DNS: an `A` (and if you use IPv6, `AAAA`) record for your domain pointing at the host.
  Certificates are issued automatically once DNS resolves and port 80 reaches Caddy.

## 2. Object storage (R2 or S3)

Create two **private** buckets: the media bucket (`property-media` by default) and
the documents bucket (`property-media-documents`, or set `STORAGE_DOCUMENTS_BUCKET`).
Create an S3 access key for them. No public access and no browser CORS are needed:
uploads go browser → web proxy → API → storage, and photographs are shown through
short-lived signed URLs. Enable bucket versioning or lifecycle rules at the
provider for an extra copy of objects — the backup script below covers the database.

## 3. Sentry (optional but recommended)

Create two projects (one Python/FastAPI, one Next.js) and set:

- `SENTRY_DSN` — server-side DSN for the API, workers and web server.
- `NEXT_PUBLIC_SENTRY_DSN` — the Next.js project's DSN; it is compiled into the web
  bundle at image build time, so set it **before** building.
- `SENTRY_RELEASE` — e.g. the git commit or a version tag; used by both sides.
- `SENTRY_TRACES_SAMPLE_RATE` — start at `0`; raise (e.g. `0.1`) only if you want
  performance traces too.
- Optionally `SENTRY_ORG`, `SENTRY_PROJECT`, `SENTRY_AUTH_TOKEN` so the web image
  build uploads source maps (readable stack traces). Without them the build still
  works; traces are just less readable.

Both SDKs run with personal-data collection restricted (`user_info` off, cookies
off, HTTP bodies off on the API; a scrubber removes passwords, tokens, cookies,
emails and phone numbers from anything that is sent). With no DSN, Sentry is off.

## 4. Configure `.env`

Copy `.env.example` to `.env` on the host (`chmod 600 .env`) and set at least:

| Variable | Production value |
|---|---|
| `APP_ENV` | `production` |
| `DOMAIN` | your public domain, e.g. `example.com` |
| `POSTGRES_PASSWORD`, `REDIS_PASSWORD` | `openssl rand -hex 24` each, different |
| `STORAGE_SECRET_KEY` | `openssl rand -hex 24` |
| `STORAGE_ENDPOINT`, `STORAGE_PUBLIC_ENDPOINT` | the https S3/R2 endpoint (same value) |
| `STORAGE_ACCESS_KEY`, `STORAGE_BUCKET`, `STORAGE_DOCUMENTS_BUCKET` | from step 2 |
| WhatsApp settings | as in [WHATSAPP.md](WHATSAPP.md); the webhook URL becomes `https://$DOMAIN/webhooks/whatsapp` |
| `SENTRY_*` | from step 3 |

The production overrides derive `APP_URL=https://$DOMAIN` and
`TRUSTED_HOSTS=$DOMAIN` from `DOMAIN`. In production the API refuses to start with
an `http://` APP_URL or storage endpoint, or with `LOG_LEVEL=DEBUG`.

## 5. Start

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build --wait
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api \
  python -m app.cli create-admin you@example.com "Your Name"
```

Then open `https://$DOMAIN` (dashboards at `/agent` and `/admin`). The API docs
(`/docs`) are off in production.

## 6. Backups

`scripts/backup.sh` writes a PostgreSQL custom-format dump (plus a checksum, and
optionally an encrypted copy and/or an object-storage archive) and prunes its own
backups older than `RETENTION_DAYS` (default 14). Run it from cron on the host:

```cron
15 3 * * * cd /opt/property-marketplace && \
  BACKUP_DIR=/opt/backups BACKUP_ENCRYPT=1 BACKUP_PASSPHRASE_FILE=… \
  ./scripts/backup.sh >>/var/log/property-marketplace-backup.log 2>&1
```

Environment is read from the shell, so keep the passphrase in a `chmod 600` env
file (`set -a; . /opt/pm-backup.env; set +a`) rather than in the crontab.
For off-site copies set `BACKUP_S3_BUCKET` (and `BACKUP_S3_ENDPOINT` for R2) and
install the AWS CLI; prune those objects with a bucket lifecycle rule — the
script's retention only deletes local files.

Restore (practice this once on a scratch database):

```bash
scripts/restore.sh /opt/backups/postgres-<stamp>.dump.enc   # BACKUP_PASSPHRASE=…
# or interactively: it asks you to type the database name before replacing anything
BACKUP_MODE=direct DATABASE_URL=postgresql://…/scratch \
  RESTORE_CONFIRM=scratch scripts/restore.sh <dump>
```

## 7. Updates and rollback

```bash
# keep the current images so you can roll back
docker tag property-marketplace-api:latest property-marketplace-api:previous
docker tag property-marketplace-web:latest property-marketplace-web:previous
scripts/backup.sh                       # always before an update
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build --wait
```

Migrations run automatically (`migrate` service) before the API starts. There is
no automatic downgrade: if a migration is bad, restore the pre-update backup.
To roll back code without a schema change, retag `:previous` as `:latest` and
`docker compose -f … up -d`.

Logs: `docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f api worker caddy`
(rotation is capped at 10 MB × 3 per service). Health: `https://$DOMAIN/api/health`
(web) and the containers' own healthchecks.

## Known limits

- **One host.** No replication or failover. The API process also runs the matching
  and WhatsApp-sending workers; do not run several `api` replicas without setting
  `WHATSAPP_WORKER_ENABLED=false` and `MATCHING_WORKER_ENABLED=false` on all but
  one (they are passed through Compose for exactly this).
- **Client IPs behind Caddy.** The API sees Caddy's address as the peer, so
  per-IP rate limits (login, search) currently apply per proxy address rather
  than per visitor. Trusting `X-Forwarded-For` needs a pinned Caddy address and
  uvicorn proxy-header settings; left as a follow-up rather than done loosely.
- Host OS patching, firewall, fail2ban and DNS are the operator's job.
- Nothing yet sends real WhatsApp messages (Meta verification, number and
  template approval are separate — see [WHATSAPP.md](WHATSAPP.md)).
