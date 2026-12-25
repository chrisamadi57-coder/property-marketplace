# SECTION: 9, Admin and agent dashboards

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED** (waiting for the Docker check)

## Gate
`bash ./scripts/verify-docker.sh` must end with `Docker gate passed.` It now also checks that
the dashboard pages are served by web and that a signed-in agent session works through web's
proxy. **Nothing has been exchanged with Meta.**

## IMPLEMENTATION
- Agent dashboard (`/agent`, after `/login` or `/register`): profile and live sessions;
  identity and business verification (upload, submit, withdraw, delete unreviewed documents);
  properties with photographs (add, order, delete); listings (create, edit, delete drafts,
  submit, withdraw, pause, resume, close as rented/sold/leased) with per-listing authority
  evidence.
- Admin dashboard (`/admin`): users (suspend/reactivate with a reason), verification queues
  (identity, business, listing authority; documents must be ticked as reviewed before
  verify/reject), listing moderation (approve/reject with the reviewed version, suspend/
  reinstate), reports (resolve/dismiss with a note) and the audit log (filter by entity type).
- The browser never calls the API directly. A same-origin Next.js proxy
  (`src/app/api/v1/[...path]`) forwards only the session cookie, content type and CSRF token to
  `API_INTERNAL_URL` and passes the response back, including `Set-Cookie`, uploads and document
  downloads. The CSRF token is held in memory only and refreshed from `/auth/me` on page load.
- No backend changes and no migration. The dashboards use only the APIs from Sections 2-8.
- Card titles are now real headings (`<h3>`), and the home page links to both dashboards.

## TEST RESULTS
- No backend code changed: 443 backend tests still pass (Python 3.13, clean clone), 96%
  coverage; ruff, format and mypy clean; dependency audits clean (the one existing Pillow
  ignore remains).
- Frontend: ESLint, TypeScript and the production build are clean. Routes: `/`, `/login`,
  `/register`, `/agent`, `/admin`, the `/api/v1` proxy and `/api/health`.
- Playwright: 10 passed (3 foundation + 7 dashboard) against a fresh migrated database with
  real storage and `APP_ENV=test` (Secure-cookie mode, as in Docker): wrong-password
  rejection, signed-out redirects, registration in the UI, the agent journey (property and
  listing forms, the identity gate on submit, document upload and submit), the non-admin
  gate, the verified journey (identity and listing authority verified by an administrator,
  then submit/approve/pause/resume in the UI) and the admin UI (verify an identity, suspend
  a user).
- The browser tests caught a real bug before it shipped: the API returns a property's
  location as a nested object, but the dashboard type had flattened it, so city/LGA showed
  blank (and would have been blanked on edit). Fixed in the type and its usages.
- A clean-clone check (fresh venv, fresh `npm ci`, backend suite, build, browser tests,
  audits) passes end to end. The Docker run itself has not happened.

## LIMITATIONS
- Seekers have no web dashboard: a seeker account that logs in is told shoppers use WhatsApp.
  Searches saved on the web still send no alerts (Sections 7-8).
- Lists load the first 100 properties/listings; queues page by 20 (audit log by 50). There is
  no search or filtering beyond status/kind/entity-type.
- Photograph thumbnails use the storage URLs returned by the API. Where storage is not
  configured (or its public endpoint is unreachable from the browser) uploads still work
  through the API but thumbnails show a placeholder.
- Reason fields are inline per row (no modal dialogs); destructive actions use a two-step
  inline confirm.
- No live Meta/WhatsApp testing; no production deployment, TLS, Sentry or backups (Section 10).

## SECURITY
- Authorization stays in the API: the dashboards hide nothing the API would allow, and every
  call goes through the existing session cookie + CSRF checks. Non-admins opening `/admin`
  (and seekers opening `/agent`) get an explanation, not data.
- The proxy forwards a header whitelist only, never the API address to the browser.
- Document downloads from the admin queue are the existing audited endpoint (admin views are
  written to the audit log), served as attachments with the API's own safe headers.

## NEXT ACTION
Run the Docker check. Then Section 10 (hardening, Sentry, backups, deployment), on approval.
