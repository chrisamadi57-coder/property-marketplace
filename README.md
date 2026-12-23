# WhatsApp Property Marketplace

A WhatsApp-first marketplace for renting, buying and leasing property.

**Status: Section 1 (foundation) is built. It is BLOCKED on one gate item: the Docker stack
has not been run on a real Docker host.** See [the report](docs/reports/SECTION-01.md).
No listings, search, authentication or WhatsApp features exist yet.

## Run with Docker

```bash
cp .env.example .env      # set POSTGRES_PASSWORD and REDIS_PASSWORD (openssl rand -hex 24)
docker compose up --build --wait
```

Web: http://localhost:3000 · API docs: http://localhost:8000/docs (not served in production).

Verify the Section 1 Docker gate (throwaway project; needs Docker Compose v2, curl, openssl):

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
in `_test`.

## API

| Method | Path | Meaning | Codes |
|---|---|---|---|
| GET | `/health/live` | API process is running; checks no dependencies | 200 |
| GET | `/health/ready` | PostgreSQL and Redis answer within the timeout | 200, 503 |
| GET | `:3000/api/health` | Web server is running | 200 |

## Layout

```
backend/app/core      config, database, Redis
backend/app/health    liveness and readiness
backend/app/modules   one package per business module (empty until its section)
backend/tests         unit, integration (real services), smoke (real server process)
frontend/src          Next.js app; e2e/ holds Playwright tests
scripts               dev-services.sh, verify-docker.sh
docs                  plan, architecture, database, roadmap, credentials, decisions, reports
```

After changing `requirements*.in`, regenerate locks:
`uv pip compile --universal --python-version 3.12 --generate-hashes requirements.in -o requirements.txt`
(then the same for `requirements-dev`).
