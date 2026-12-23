# Roadmap

| Section | Scope | Status | External need |
|---|---|---|---|
| 1 | Foundation, health checks, Docker | **BLOCKED**: run `verify-docker.sh` on a Docker host | Docker |
| 2 | Models, Alembic, registration, sessions, roles, ownership | Not started | none |
| 3 | Properties, listings, images, object storage | Not started | none (local S3-compatible server for tests, chosen here) |
| 4 | Verification, moderation, audit | Not started | none |
| 5 | Search and PostGIS | Not started | none |
| 6 | WhatsApp webhooks, client, conversations | Not started | Meta test assets for the live part of the gate |
| 7 | Saved searches, matching, outbox | Not started | none |
| 8 | Celery, templates, alerts, digests, retries | Not started | approved templates for live sends |
| 9 | Admin and agent dashboards | Not started | none |
| 10 | Hardening, Sentry, backups, deployment | Not started | hosting, domain, TLS, R2, Sentry DSN |

Start early, because approval takes calendar time outside our control: Meta business
verification, a dedicated phone number, and template review.
