# Architecture

Status: health checks, identity, authentication, ownership, properties, listings and photographs
exist. Everything else is the design.

## Verification and moderation (implemented)
- Verification is a second small state machine (`agents/verification.py`).
- An administrator's decision names what was reviewed (document ids, listing version), so content
  swapped after review is refused. Decisions lock the row and commit with their audit record.
- Documents are never presigned: the API checks access on each download, serves them as attachments
  and audits administrator views.

## WhatsApp (implemented)
`modules/whatsapp` handles the webhook, sending and the worker; `modules/conversations` holds the
chat flow. PostgreSQL is the queue, and the worker is a task inside the API process, so no extra
service is needed yet. Details in `WHATSAPP.md`.

## Search (implemented)
`modules/search` holds the criteria and the query, to be reused by saved searches and WhatsApp.
It shares the definition of "public" with the listing view, searches only the rounded position, and
refuses unknown parameters so a mistyped filter is not silently ignored. Pages are offset based with
an exact total.

## Listings and media (implemented)
- The listing state machine is data (`listings/state.py`); every status change goes through it.
- One function, `is_public`, defines public visibility. The public view omits the street address and
  rounds coordinates to three decimals (about 100 m).
- Uploads are checked (extension, signature, size, pixel count), re-encoded to JPEG without
  metadata, and stored under random keys in a private bucket. Links are presigned and expire.
- A change to a reviewed listing, its property or its photographs sends it back to review.

## Authentication (implemented)
- Email + password (Argon2id) for the web; WhatsApp users are identified by BSUID/phone. Web
  input can never set a phone number or BSUID. Linking the two needs a code sent over WhatsApp
  (Section 6).
- Server-side sessions: random token in an HttpOnly, SameSite=Lax cookie (`__Host-`, Secure outside
  development); only its SHA-256 is stored. Absolute and idle expiry; revocable.
- CSRF token derived from the session token, required on state-changing requests; JSON-only bodies.
- Roles are enforced by dependencies, ownership by `require_owner` in services (404, not 403).
- Rate limits in Redis; authentication refuses requests if Redis is down.

```
WhatsApp user -> Meta Cloud API -> POST /webhooks/whatsapp (FastAPI)
                                     verify signature, store event, enqueue, 200
Admin/agent  -> Next.js (server) -> FastAPI -> services -> repositories -> PostgreSQL/PostGIS
                                                   |-> outbox -> Celery (Redis) -> Cloud API
                                                   |-> object storage (public / private buckets)
```

## Layers inside each module
`router` (HTTP only) → `service` (rules, transaction boundary) → `repository` (queries) →
`models` (SQLAlchemy). `schemas` holds Pydantic I/O types. External APIs sit behind a client
class injected into services. Modules call each other through services, never each other's tables.

## Key decisions
- **Modular monolith**: one codebase; API and Celery worker are two processes of the same image.
- **Factory app** (`create_app`): no import-time side effects; tests inject settings.
- **Async API, one driver**: psycopg 3 serves async FastAPI and sync Alembic/Celery.
- **Liveness vs readiness**: a database outage returns 503 on readiness but does not kill the API.
- **Browser never calls the API directly**: Next.js calls it server-side (`API_INTERNAL_URL`).
- **Webhook idempotency** (S6): unique `(provider, event_key)` in `webhook_events`. The event is
  committed before the 200 response; a sweeper re-enqueues unprocessed rows if Redis was down.
- **Events** (S7): approval writes the listing change and an `outbox_events` row in one
  transaction, so a crash cannot lose a `listing-approved` event.
- **Delivery** (S8): at-least-once jobs plus a unique delivery key. A send whose outcome is unknown
  (timeout after request) is marked `unknown` and not blindly resent; exactly-once is impossible.
- **Messaging rules** (S8): free-form messages only inside the 24-hour customer service window;
  otherwise an approved template, and only with a recorded opt-in. STOP is honoured immediately.

## Security baseline
Secrets only from environment (`SecretStr`, never logged); readiness errors logged by exception
class only; API docs off in production; containers run as non-root; database and Redis ports are
bound to localhost and require passwords. TLS termination and network policy: Section 10.

Planned: HMAC verification of webhooks over the raw body,
private bucket with short-lived presigned URLs for identity documents, image re-encoding with
metadata (GPS) stripped, and a retention policy for identity documents (Nigeria Data Protection
Act 2023 applies; have it reviewed by someone qualified).
