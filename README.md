# WhatsApp Property Marketplace

A WhatsApp-first marketplace for renting, buying and leasing property.

**Status: Section 1 is complete. Section 2 (database and authentication) is built and its tests
pass, but it is BLOCKED until the changed Docker stack is verified again.** See
[the report](docs/reports/SECTION-02.md). Listings, search and WhatsApp do not exist yet.

## Run with Docker

```bash
cp .env.example .env      # set POSTGRES_PASSWORD and REDIS_PASSWORD (openssl rand -hex 24)
docker compose up --build --wait
```

Web: http://localhost:3000 · API docs: http://localhost:8000/docs (not served in production).

Migrations run automatically (the one-shot `migrate` service). Create the first administrator:

```bash
docker compose exec api python -m app.cli create-admin you@example.com "Your Name"
```

Verify the Docker stack (throwaway project; needs Docker Compose v2, curl, openssl):

```bash
./scripts/verify-docker.sh
```

## Run without Docker

Needs Python 3.12+, Node 24, PostgreSQL 18 + PostGIS 3, Redis 8. Fill in **every**
`CHANGE_ME` in `.env` with the same passwords you set above.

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

## Testing

```bash
set -a; . ./.env; set +a
cd backend && pytest --cov && ruff check . && ruff format --check . && mypy app tests

cd ../frontend
npm run lint && npm run typecheck && npm run build
npx playwright install chromium
npm run test:e2e          # the API must be running; uses ports 3100 and 3101
```

Integration tests need real PostgreSQL and Redis (`TEST_DATABASE_URL`, `TEST_REDIS_URL`).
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
| GET | `/api/v1/admin/users` | admin | `limit` 1-100, `offset` |
| POST | `/api/v1/admin/users/{id}/suspend`, `/reactivate` | admin | needs `reason`; audited |

Operator commands: `python -m app.cli create-admin|set-status`.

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
