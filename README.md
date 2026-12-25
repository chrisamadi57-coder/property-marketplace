# WhatsApp Property Marketplace

A WhatsApp-first marketplace for renting, buying and leasing property.

**Status: Sections 1-9 are complete; Section 10 (hardening, backups, deployment) is built and
awaiting its Docker check. WhatsApp has not been tested against Meta.** See [the Section 10 report](docs/reports/SECTION-10.md), [the Section 9 report](docs/reports/SECTION-09.md) and [deployment](docs/DEPLOYMENT.md). See
[WhatsApp](docs/WHATSAPP.md).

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

# scheduled work (alerts, expiry): two more terminals, in backend with the same environment
celery -A app.worker worker --concurrency=1
celery -A app.worker beat --schedule=/tmp/celerybeat-schedule      # exactly one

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
  -s3 -s3.port=8333 -volume.max=100 -master.volumeSizeLimitMB=128 -master.telemetry=false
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
                          # E2E_ADMIN_EMAIL/E2E_ADMIN_PASSWORD enable the admin approval tests
```

Integration tests need real PostgreSQL, Redis and object storage (`TEST_DATABASE_URL`,
`TEST_REDIS_URL`, `TEST_STORAGE_*`). Use a disposable store whose keys match `TEST_STORAGE_*`, started with `-volume.max=500`
(every storage test creates its own buckets).
They fail, not skip, when those are missing, and refuse a database whose name does not end
in `_test`. The database user needs `CREATEDB`: each test clones its own temporary database.

## API

Interactive docs: `/docs` (off in production). State-changing calls made with a session cookie
need the `X-CSRF-Token` header returned by login and `/me`.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET, POST | `/webhooks/whatsapp` | Meta | signed; see [WhatsApp](docs/WHATSAPP.md) |
| GET | `/health/live`, `/health/ready` | anyone | ready returns 503 if PostgreSQL or Redis is down |
| POST | `/api/v1/auth/register` | anyone | email, password (12-128), display_name, role seeker/owner/agent |
| POST | `/api/v1/auth/login` | anyone | sets the session cookie; returns `csrf_token` |
| GET | `/api/v1/auth/me` | signed in | |
| POST | `/api/v1/auth/logout` | signed in | |
| GET, DELETE | `/api/v1/auth/sessions[/{id}]` | signed in | own sessions only |
| GET | `/api/v1/agents/me` | owner, agent | |
| GET | `/api/v1/agents/{id}` | that provider, admin | others get 404 |
| PATCH | `/api/v1/agents/{id}` | that provider | `business_name` only |
| POST, GET | `/api/v1/saved-searches` | signed in | `criteria` as in search, `frequency`; at most 10 |
| PATCH, DELETE | `/api/v1/saved-searches/{id}` | its owner | `status` active/paused, `frequency` |
| GET | `/api/v1/saved-searches/{id}/matches` | its owner | only listings still public |
| POST | `/api/v1/saved-searches/{id}/matches/seen` | its owner | |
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
| GET | `/api/v1/public/listings` | anyone | search; see below |
| GET | `/api/v1/public/listings/{id}` | anyone | only if approved and available, else 404 |
| POST | `/api/v1/verification/documents?kind=&listing_id=` | owner, agent | multipart `file`; PDF, JPEG, PNG |
| GET | `/api/v1/verification/documents` | owner, agent | own documents |
| GET | `/api/v1/verification/documents/{id}/content` | its owner, admin | download; admin views are audited |
| DELETE | `/api/v1/verification/documents/{id}` | its owner | only unreviewed, not while pending |
| POST | `/api/v1/verification/{kind}/submit`, `/withdraw` | owner, agent | identity, business, listing_authority |
| POST | `/api/v1/public/listings/{id}/reports` | signed in | reason + details; not your own listing |
| GET | `/api/v1/admin/verifications?kind=` | admin | pending requests with their documents |
| GET | `/api/v1/admin/agents/{id}/documents` | admin | |
| POST | `/api/v1/admin/verifications/{kind}/{subject_id}/{decision}` | admin | verify, reject, suspend, reinstate |
| GET | `/api/v1/admin/listings?status=` | admin | default: pending_review, oldest first |
| POST | `/api/v1/admin/listings/{id}/approve`, `/reject` | admin | must send the reviewed `version` |
| POST | `/api/v1/admin/listings/{id}/suspend`, `/reinstate` | admin | needs `reason` |
| GET, POST | `/api/v1/admin/reports[/{id}/resolve\|dismiss]` | admin | |
| GET | `/api/v1/admin/audit-logs` | admin | filter by `entity_type`, `entity_id` |
| GET | `/api/v1/admin/users` | admin | `limit` 1-100, `offset` |
| POST | `/api/v1/admin/users/{id}/suspend`, `/reactivate` | admin | needs `reason`; audited |

Operator commands: `python -m app.cli create-admin|set-status|init-storage|purge-media|chat`.
Run `purge-media` now and then to remove files left behind by failed deletions or uploads (photographs and documents).

## Search

`GET /api/v1/public/listings` returns only live listings. All parameters are optional.

| Parameter | Meaning |
|---|---|
| `transaction_type` | `rent`, `sale` or `lease` |
| `category`, `amenity` | repeatable; any of the categories, all of the amenities |
| `state`, `lga`, `city`, `neighbourhood` | exact name, any letter case |
| `min_price`, `max_price` | need `transaction_type`; rent is compared per year; `currency` defaults to NGN |
| `min_bedrooms`, `min_bathrooms`, `min_parking`, `furnishing`, `condition` | property details |
| `authority_verified` | `true` for verified listing authority only |
| `latitude`, `longitude`, `radius_km` | distance search; default 5 km, 0.5 to 50 |
| `sort` | `newest` (default), `price_asc`, `price_desc`, `distance` |
| `page`, `page_size` | 20 per page by default, at most 50; at most page 500 |

Example: `/api/v1/public/listings?transaction_type=rent&city=Ikeja&max_price=3600000&min_bedrooms=2`

Distances are measured to the rounded public position (about 100 m), never the exact one.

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

## Dashboards

- **Agent dashboard** (`/agent`, login at `/login`, registration at `/register`): profile and
  sessions, identity and business verification documents, properties and their photographs, and
  listings (create, edit, submit, withdraw, pause, resume, close) including per-listing
  authority evidence.
- **Admin dashboard** (`/admin`): users (suspend/reactivate), the verification queues, listing
  moderation, reports and the audit log. Tabs: Users, Verifications, Listings, Reports,
  Audit logs.

The browser never calls the API directly. Pages call a same-origin proxy
(`frontend/src/app/api/v1/[...path]`) which forwards only the session cookie, content type and
CSRF token to `API_INTERNAL_URL` and passes the response (including `Set-Cookie`) back. The CSRF
token is kept in memory only and refreshed from `/auth/me` on each page load.

The Playwright tests (`frontend/e2e/dashboard.spec.ts`) cover login, registration, the agent
journey and admin decisions in the UI. The approval-flow tests need an administrator account:
create one, then set `E2E_ADMIN_EMAIL` and `E2E_ADMIN_PASSWORD` before `npm run test:e2e`;
without them those tests are skipped.
