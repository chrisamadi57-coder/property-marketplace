# Roadmap

| Section | Scope | Status | External need |
|---|---|---|---|
| 1 | Foundation, health checks, Docker | **PASS** | Docker |
| 2 | Identity models, Alembic, registration, sessions, roles, ownership | **PASS** | Docker |
| 3 | Properties, listings, images, object storage | **PASS** | Docker |
| 4 | Verification, moderation, audit | **PASS** | Docker |
| 5 | Search and PostGIS | **PASS** | Docker |
| 6 | WhatsApp webhooks, client, conversations | **PASS**; live test not run | Docker; Meta test assets |
| 7 | Saved searches, matching, outbox | **PASS** | Docker |
| 8 | Celery, templates, alerts, digests, retries | Complete (Docker gate passed 2026-12-23) | approved templates for live sends |
| 9 | Admin and agent dashboards | Built; awaiting Docker check | none |
| 10 | Hardening, Sentry, backups, deployment | Not started | hosting, domain, TLS, R2, Sentry DSN |

Start early, because approval takes calendar time outside our control: Meta business
verification, a dedicated phone number, and template review.
