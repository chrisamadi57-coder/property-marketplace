# SECTION: 1, Project foundation

Date: 2026-12-23. **COMPLETION STATUS: PASS**

## Gate
| Required test | Result | Evidence |
|---|---|---|
| Backend starts | PASS | real uvicorn process over HTTP (smoke test) |
| Frontend starts | PASS | production build in Chromium |
| PostgreSQL connection works | PASS | real PostgreSQL 18; also in the Docker run |
| Redis connection works | PASS | real Redis 8; also in the Docker run |
| Health checks succeed | PASS | tests; 503 and recovery also in the Docker run |
| Docker services start successfully | PASS | `verify-docker.sh`, run by the project owner |

### Docker verification (run by the project owner, not on the build machine)
The owner reported that the gate passed: all services healthy; API reaches PostgreSQL and Redis;
frontend reaches API; PostgreSQL 18 and PostGIS 3; non-root application containers; 503 during
Redis and PostgreSQL failures and recovery after restart; clean teardown. The raw output is not
stored in this repository.

## IMPLEMENTATION
**Features:** FastAPI app factory; environment settings with masked secrets; async PostgreSQL
and Redis clients; session dependency; `/health/live`, `/health/ready`; Next.js status page and
`/api/health`; Dockerfiles; Compose stack; native dev-service script; CI workflow; design docs.

**Files created:** the repository was empty, so all files are new (`git ls-files`).
**Files modified:** none pre-existing. Framework scaffolds were generated, then edited.

**Architectural decisions:** see `../ARCHITECTURE.md` and `../DECISIONS.md`. Module packages
exist as empty, documented packages; no placeholder behaviour. Alembic, Celery and object storage
are not configured until their sections.

## TEST RESULTS
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| pytest: unit, integration, smoke (Python 3.13) | 26 | 26 | 0 | 0 |
| same suite on Python 3.12 | 26 | 26 | 0 | 0 |
| Playwright (3 tests, repeated 5 times) | 15 | 15 | 0 | 0 |

Backend coverage: 99% of 131 statements, with branches. Frontend coverage: not measured.
Also clean: ruff, ruff format, mypy strict, ESLint (no warnings), tsc, Next.js build.

**Final regression:** the pytest suite (26/26) and Playwright (3/3) were rerun on Python 3.13
from a fresh clone of commit `f049638` with newly installed locked dependencies; lint, types,
build, `npm audit` and `pip-audit` were clean. The Python 3.12 and repeated browser runs above
are from the initial build; no application code has changed since.

**Not run:** the GitHub Actions workflow (no remote repository). It is not a Section 1 gate item.

## ISSUES
| Problem | Root cause | Fix |
|---|---|---|
| Browser test failed: two elements per status | streaming fallback and result briefly coexisted with the same test ID | test IDs only on resolved rows; assertions tightened |
| `verify-docker.sh` could pass a broken stack | `set -e` ignores failures left of `&&` | explicit `\|\| fail`; confirmed non-zero exit with a stub `docker` |
| Lint/type errors on first run | long import; unneeded `type: ignore` | corrected |

**Remaining limitations:** no Sentry, TLS, digest-pinned images or backups yet (Section 10);
readiness is unauthenticated and reveals which dependency is down, so restrict it at the proxy
in production; `python-dotenv` and similar arrive as transitive dependencies.

## SECURITY
**Checks:** `pip-audit` on both lock files and `npm audit`: no known vulnerabilities. Tests show
secrets are not in settings `repr`, validation errors, readiness responses or readiness logs;
server logs were searched for the real passwords after forced failures (none found). Tracked
files contain no local passwords and `.env` is ignored. Docs are disabled in production.
Dependencies are locked (backend with hashes).

**Identified vulnerabilities:** none known. This is not a penetration test, and there is no
authentication or user input beyond health routes yet. Image OS packages were not scanned.

## NEXT ACTION
Wait for approval to start Section 2. Before its schema is written, confirm the proposals in
`../IMPLEMENTATION_PLAN.md`, especially the BSUID identity change.
