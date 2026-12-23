# Architecture

Status: only the health checks, configuration and connections exist. The rest is the design.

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

Planned: Argon2id passwords, server-side sessions in HttpOnly/Secure/SameSite cookies with CSRF
protection, service-layer ownership checks, HMAC verification of webhooks over the raw body,
private bucket with short-lived presigned URLs for identity documents, image re-encoding with
metadata (GPS) stripped, and a retention policy for identity documents (Nigeria Data Protection
Act 2023 applies; have it reviewed by someone qualified).
