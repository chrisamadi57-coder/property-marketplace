# WhatsApp Property Marketplace

A WhatsApp-first marketplace for renting, buying and leasing property.

**Status: Sections 1 and 2 are complete. Section 3 (properties, listings, photographs) is built and
its tests pass, but it is BLOCKED until the changed Docker stack is verified.** See
[the report](docs/reports/SECTION-03.md). Verification/moderation, search and WhatsApp do not exist
yet, so no listing can be approved through the product.

## Run with Docker

```bash
cp .env.example .env      # set POSTGRES_PASSWORD, REDIS_PASSWORD and STORAGE_SECRET_KEY
                          # (each: openssl rand -hex 24)
docker compose up --build --wait
```

Web: http://localhost:3000 · API docs: http://localhost:8000/docs (not served in production).

Migrations and the media bucket are set up automatically (one-shot `migrate` and `init-storage`
services). Photographs are kept in a private bucket in a local SeaweedFS store. Create the first administrator:

```bash
docker compose exec api python -m app.cli create-admin you@example.com "Your Name"
```

Verify the Docker stack (throwaway project; needs Docker Compose v2, curl, openssl):

```bash
./scripts/verify-docker.sh
```

## Run without Docker

Needs Python 3.12+, Node 24, PostgreSQL 18 + PostGIS 3, Redis 8 and, for photographs,
an S3-compatible store (below). Fill in **every** `CHANGE_ME` in `.env` with the same passwords you
set above.

```bash
scripts/dev-services.sh start        # set SERVICES_BIN=/path/to/bin if not on PATH
set -a; . ./.env; set +a

cd backend
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:create_app --factory --port 8000

# second terminal (from the repo root)
set -a; . ./.env; set +a
cd frontend && npm ci && npm run build && npm start
```

### Object storage without Docker

Any S3-compatible service works, including Cloudflare R2. To run one locally, download the
[SeaweedFS 4.59](https://github.com/seaweedfs/seaweedfs/releases/tag/4.59) `weed` binary:

```bash
set -a; . ./.env; set +a
AWS_ACCESS_KEY_ID="$STORAGE_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$STORAGE_SECRET_KEY" \
  weed server -dir=/var/tmp/marketplace-media -ip=127.0.0.1 -ip.bind=127.0.0.1 \
  -s3 -s3.port=8333 -master.volumeSizeLimitMB=128 -master.telemetry=false
```

Set `STORAGE_ENDPOINT=http://127.0.0.1:8333`, then once: `python -m app.cli init-storage` (from
`backend`). Without storage settings everything else works and photograph uploads return 503.

## Testing

```bash
set -a; . ./.env; set +a
cd backend && pytest --cov && ruff check . && ruff format --check . && mypy app tests

cd ../frontend
npm run lint && npm run typecheck && npm run build
npx playwright install chromium
npm run test:e2e          # the API must be running; uses ports 3100 and 3101
```

Integration tests need real PostgreSQL, Redis and object storage (`TEST_DATABASE_URL`,
`TEST_REDIS_URL`, `TEST_STORAGE_*`). Use a disposable store whose keys match `TEST_STORAGE_*`.
They fail, not skip, when those are missing, and refuse a database whose name does not end
in `_test`. The database user needs `CREATEDB`: each test clones its own temporary database.

## API

Interactive docs: `/docs` (off in production). State-changing calls made with a session cookie
need the `X-CSRF-Token` header returned by login and `/me`.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/health/live`, `/health/ready` | anyone | ready returns 503 if PostgreSQL or Redis is down |
| POST | `/api/v1/auth/register` | anyone | email, password (12-128), display_name, role seeker/owner/agent |
| POST | `/api/v1/auth/login` | anyone | sets the session cookie; returns `csrf_token` |
| GET | `/api/v1/auth/me` | signed in | |
| POST | `/api/v1/auth/logout` | signed in | |
| GET, DELETE | `/api/v1/auth/sessions[/{id}]` | signed in | own sessions only |
| GET | `/api/v1/agents/me` | owner, agent | |
| GET | `/api/v1/agents/{id}` | that provider, admin | others get 404 |
| PATCH | `/api/v1/agents/{id}` | that provider | `business_name` only |
| POST, GET | `/api/v1/properties` | owner, agent | create; list own |
| GET | `/api/v1/properties/{id}` | its owner, admin | |
| PATCH, DELETE | `/api/v1/properties/{id}` | its owner | delete is refused while listings exist |
| POST | `/api/v1/properties/{id}/images` | its owner | multipart `file`; JPEG, PNG or WebP, 10 MB |
| PUT | `/api/v1/properties/{id}/images/order` | its owner | every image id, in order; first is the cover |
| DELETE | `/api/v1/properties/{id}/images/{image_id}` | its owner | |
| POST, GET | `/api/v1/listings` | owner, agent | create; list own, `?status=` |
| GET | `/api/v1/listings/{id}` | its provider, admin | |
| PATCH, DELETE | `/api/v1/listings/{id}` | its provider | delete only a never-published draft |
| POST | `/api/v1/listings/{id}/submit` | its provider | identity must be verified |
| POST | `/api/v1/listings/{id}/withdraw`, `/pause`, `/resume`, `/close` | its provider | close = rented, sold or leased |
| GET | `/api/v1/public/listings/{id}` | anyone | only if approved and available, else 404 |
| GET | `/api/v1/admin/users` | admin | `limit` 1-100, `offset` |
| POST | `/api/v1/admin/users/{id}/suspend`, `/reactivate` | admin | needs `reason`; audited |

Operator commands: `python -m app.cli create-admin|set-status|init-storage|purge-media`.
Run `purge-media` now and then to remove files left behind by failed deletions or uploads.

## Layout

```
backend/app/core      config, database, Redis
backend/app/health    liveness and readiness
backend/app/modules   one package per business module (later ones empty until their section)
backend/migrations    Alembic revisions
backend/tests         unit, integration (real services), smoke (real server process)
frontend/src          Next.js app; e2e/ holds Playwright tests
scripts               dev-services.sh, verify-docker.sh
docs                  plan, architecture, database, roadmap, credentials, decisions, reports
```

After changing `requirements*.in`, regenerate locks:
`uv pip compile --universal --python-version 3.12 --generate-hashes requirements.in -o requirements.txt`
(then the same for `requirements-dev`).
