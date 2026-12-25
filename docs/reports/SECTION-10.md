# SECTION: 10, Hardening, Sentry, backups and deployment

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED** (waiting for the Docker check)

## Gate
`bash ./scripts/verify-docker.sh` must end with `Docker gate passed.` It now also checks that
the production Compose override parses and that `scripts/backup.sh` produces a readable dump
against the verify stack. **No real Sentry, hosting, domain, R2 or Meta account was used.**

## IMPLEMENTATION
- Hardening (API): a security-headers middleware on every response (nosniff, referrer-policy,
  frame options, a restrictive CSP for non-docs API responses, HSTS in production over secure
  transport, `Cache-Control: no-store` for authenticated paths and all non-GET responses),
  request IDs (`X-Request-ID`, echoed into log lines), an optional trusted-hosts allowlist, and
  production settings validation (https APP_URL/storage/WhatsApp endpoints, no DEBUG logging).
- Sentry: backend (`sentry-sdk` 3.1.0) and frontend (`@sentry/nextjs` 11.29.0), both off unless
  a DSN is set (`SENTRY_DSN`; `NEXT_PUBLIC_SENTRY_DSN` for the browser bundle). Personal-data
  collection is restricted (no user info/cookies/HTTP bodies) and a scrubber filters passwords,
  tokens, cookies, emails and phone numbers before anything is sent. Web source-map upload at
  build time is optional (`SENTRY_ORG`/`SENTRY_PROJECT`/`SENTRY_AUTH_TOKEN` build args).
- Backups: `scripts/backup.sh` (PostgreSQL custom-format dump via Compose or `DATABASE_URL`,
  SHA-256 checksum, optional openssl encryption, optional storage-dir archive, optional S3/R2
  copy, retention pruning) and `scripts/restore.sh` (refuses without typing/setting the exact
  database name, decrypts `.enc` files, validates storage archives before extracting).
- Deployment: `docker-compose.prod.yml` (only Caddy publishes ports; the local SeaweedFS
  service is profile-gated off; read-only filesystems, dropped capabilities, no-new-privileges,
  tmpfs and log rotation on the app services; `APP_ENV=production`) and `deploy/Caddyfile`
  (automatic HTTPS for `$DOMAIN`; `/webhooks/*` straight to the API, everything else to web).
- `.env.example` documents the new production/Sentry/backup settings; `docs/DEPLOYMENT.md`
  is the operator runbook (host/DNS, R2 buckets, Sentry projects, backup cron with a restore
  drill, update/rollback).
- No database migration. New dependencies: `sentry-sdk==3.1.0` (backend lock) and
  `@sentry/nextjs@^11.29.0` (frontend lock).

## TEST RESULTS
- 457 backend tests pass in a clean clone (Python 3.13), 95% coverage; ruff, format and mypy
  clean; pip-audit and npm audits clean (the one existing Pillow ignore remains). 14 new tests
  cover the security headers, request IDs, no-store rules, HSTS gating, trusted hosts,
  production settings validation, and Sentry init/scrubbing (with a fake DSN — init is called,
  nothing is sent to a real Sentry).
- Frontend: ESLint, TypeScript and the production (Turbopack) build are clean with the Sentry
  wrapper; with no DSN configured it is a no-op. Playwright: 11 passed against a fresh migrated
  database, including a new hardening-headers check on the home page.
- Backup/restore were exercised natively against a real PostgreSQL: plain and encrypted dumps
  restore to the exact original rows, SHA-256 checksums verify, a storage archive round-trips,
  and restoring with the wrong confirmation name is refused without touching data.
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml config` parses: only Caddy
  publishes ports and the local storage service is excluded. The backend image builds with the
  new locked dependencies.
- The Docker gate itself has not been run by the user yet.

## LIMITATIONS
- Nothing was deployed: no real host, domain, certificate, R2 bucket, Sentry project or Meta
  asset exists yet, so TLS issuance, R2 signed URLs and live Sentry delivery are unproven.
- Per-IP rate limits see the reverse proxy's address, not the visitor's (see DEPLOYMENT.md).
- Single host and single API process (the matching and WhatsApp-send workers run inside it);
  scaling out needs the documented worker toggles.
- Backups cover PostgreSQL (and a local storage directory if pointed at one). R2 objects rely
  on the provider's versioning/lifecycle, which the runbook tells the operator to enable.
- Sentry source maps are only uploaded when the optional build-time token is supplied.
- WhatsApp live sending still needs Meta verification, a number and an approved template.

## SECURITY
- The production override removes every published port except Caddy's 80/443, drops Linux
  capabilities, forbids privilege escalation and makes app filesystems read-only (tmpfs /tmp).
- Secrets stay in `.env` (chmod 600 in the runbook); DSNs are settings/secret values, and the
  only publishable one (`NEXT_PUBLIC_SENTRY_DSN`) is designed to be public.
- Backup dumps hold the whole database: the runbook encrypts them and keeps the passphrase in
  a separate permission-restricted env file; restore requires naming the target database.

## NEXT ACTION
Run the Docker check. That completes the roadmap (Sections 1-10); live deployment needs the
external accounts in the runbook.
