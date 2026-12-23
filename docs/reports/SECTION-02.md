# SECTION: 2, Database and authentication

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED**

All Section 2 tests pass. The block is a regression check: this section changes the Docker image,
`docker-compose.yml` and `verify-docker.sh`, and the changed stack has not run on real Docker.

## Gate
| Required test | Result |
|---|---|
| Migrations run successfully (empty → head → base → head; no model drift) | PASS |
| User registration works | PASS |
| Duplicate accounts are rejected (including concurrent requests) | PASS |
| Authentication works | PASS |
| Invalid credentials are rejected | PASS |
| Role restrictions work | PASS |
| Unauthorised resource access is blocked | PASS |
| Docker stack with migrations (regression) | **NOT RUN** |

## IMPLEMENTATION
**Features:** migration `0001` (users, agents, user_sessions, audit_logs, PostGIS); registration;
Argon2id passwords; server-side sessions, logout, session list/revoke; CSRF protection; rate
limiting; roles; ownership checks; provider profiles; admin user list, suspend and reactivate with
append-only audit; operator CLI; WhatsApp sender → account resolution (no caller until Section 6).

**Created:** `backend/alembic.ini`, `backend/migrations/`, `app/models.py`, `app/cli.py`,
`app/core/{models,errors,http}.py`, code in modules `users`, `agents`, `authentication`,
`audit_logs`, `administration`; tests under `tests/`.
**Modified:** `main.py`, `config.py`, `pyproject.toml`, requirement files, `Dockerfile`,
`.dockerignore`, `docker-compose.yml` (adds one-shot `migrate`; two session settings),
`verify-docker.sh` (checks migrations, registration, login), `.env.example`, docs.

**Decisions:** only identity tables now, the rest with their sections. Migrations run in a
separate one-shot service so API replicas never race. Ownership failures return 404.

## TEST RESULTS
| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| pytest (unit, integration with real PostgreSQL 18 + Redis, smoke) | 108 | 0 | 0 |
| Playwright | 3 | 0 | 0 |

Coverage 93% of statements and branches. `app/cli.py` shows 46% because its tests run it as a
subprocess, which coverage does not follow. Lint, format, mypy strict, ESLint, tsc and build clean.

**Sabotage check:** 11 security controls were disabled one at a time; the suite failed for each.
The first pass missed one (per-request suspension check, masked by session revocation); a test was
added and the sabotage is now caught.

**Partial container evidence:** the built backend image ran `alembic upgrade head` against a real
database. Compose v5.8.1 with rootless Podman and a stand-in image showed that `up --wait`
succeeds after a successful one-shot service and stops the API when it fails. The new checks in
`verify-docker.sh` passed against the app run natively.

### To clear the block
`bash scripts/verify-docker.sh` → expect `Docker gate passed.` and exit code 0.

## ISSUES
| Problem | Root cause | Fix |
|---|---|---|
| Suspension status check untested | revocation hid it | dedicated test |
| Default 422 response would echo passwords | FastAPI includes submitted input | custom handler, tested |
| Type errors on first run | missing generic arguments, header types | corrected |

**Remaining limitations**
- Email addresses are not verified, so someone can register an address they do not own.
- No password change or reset (needs email delivery or the WhatsApp link from Section 6).
- Registration answers 409 for a known email, which reveals that the account exists.
- Per-IP limits see the direct peer. Behind a proxy or the Next.js server all users share one
  address until trusted forwarding is configured (must be done in Section 9).
- Account-level limits are per address, so a many-address attack on one account is not capped.
- Expired sessions are not purged (needs the Section 8 scheduler).
- A recycled phone number held by a phone-only account raises `PhoneInUse` for manual handling.

## SECURITY
**Checked by tests:** privilege escalation at registration and profile update; cross-user access;
every non-public `/api/` route rejects anonymous calls; forged, expired, idle and revoked
sessions; CSRF; cross-site content type; SQL-injection strings; rate limits; fail-closed on Redis
outage; secrets not echoed; hashes and tokens not stored in clear; audit log immutable.
`pip-audit` and `npm audit` found no known vulnerabilities.

**Identified vulnerabilities:** the limitations above; the first three should be resolved before
public launch. No penetration test or image OS scan. The audit trigger does not stop a database
superuser, and the app currently connects as one (use a restricted role in Section 10).

## NEXT ACTION
Run the Docker verification. Section 3 starts only after it passes and you approve.
