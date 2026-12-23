# SECTION: 1, Project foundation

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED**

Everything that can run on the build machine passes. The gate item *"Docker services start
successfully"* has not been executed: there is no Docker daemon or root access here.

## Gate
| Required test | Result | How it was checked |
|---|---|---|
| Backend starts | PASS | real uvicorn process over HTTP (smoke test); backend image also run |
| Frontend starts | PASS | production build in Chromium; frontend image also run |
| PostgreSQL connection works | PASS | real PostgreSQL 18.7 |
| Redis connection works | PASS | real Redis 8.12.2 |
| Health checks succeed | PASS | tests, plus a manual stop/restart drill on both services (200 → 503 → 200) |
| Docker services start successfully | **NOT RUN** | see below |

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

**Not run:** `scripts/verify-docker.sh` against real Docker, and the GitHub Actions workflow
(no remote repository).

### Partial container evidence (not a substitute for the gate)
- Docker Compose v5.8.1 accepted `docker-compose.yml` and rejected a missing password.
- With rootless Podman, the backend image built from the committed Dockerfile. The frontend
  image built only after removing `--chown=node:node` in a temporary copy.
- Both images ran against the native PostgreSQL and Redis with `--user 0` and host networking.
- The official PostgreSQL image could not start: its `chown` to a second user ID is impossible
  with the single ID this sandbox can map.
- So the Compose stack, container healthchecks, start-up order, volumes, service DNS and the
  non-root runtime are **unverified**.

### To clear the block
Run `./scripts/verify-docker.sh` on any machine with Docker Compose v2 (or push to GitHub; the
`docker` CI job runs it). It should end with `Docker gate passed.` If it fails, send the output.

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
1. Run the Docker verification; Section 1 becomes PASS if it succeeds.
2. Confirm the proposals in `../IMPLEMENTATION_PLAN.md`, especially the BSUID identity change.
3. Approve Section 2. It will not start before then.
