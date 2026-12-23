# Implementation plan

## Repository inspection (2026-12-23)
The workspace was empty: no code, dependencies, configuration or Git history. Nothing to
preserve or integrate. The build machine has no Docker daemon and no root.

## Approach
One modular monolith (FastAPI), one Next.js dashboard, PostgreSQL + PostGIS as the system of
record, Redis for cache/queue/rate limits, Celery workers from Section 8. Sections are built in
the order of the brief; each ends with tests, a report and approval. See `ROADMAP.md`.

## Conflicts and gaps in the brief, with the proposed resolution
The owner approved Section 2 on 2026-12-23 without changes, so these proposals are adopted.

| # | Issue | Proposed resolution |
|---|---|---|
| 1 | WhatsApp phone number is named as primary identity, but since 2026 webhooks can omit it for users with a username. Meta provides a business-scoped user ID (BSUID). | Key WhatsApp identity on BSUID; phone is optional and verified when present. At least one is required. |
| 2 | "Unverified providers cannot publish" leaves drafting open. | Unverified providers may save drafts; submitting for review requires `verified`. |
| 3 | "Pause listing" is required but no `paused` state is listed. | Keep the listed states; add `paused_at`. Public = approved, not paused, not expired. |
| 4 | Saved properties, enquiries, consent, web sessions and reliable events need storage not in the minimum table list. | Add `saved_listings`, `enquiries`, `notification_consents`, `user_sessions`, `outbox_events`. |
| 5 | "Rent" and "lease" are separate transaction types without a definition. | Treat as distinct labels, no behavioural difference except final state (`rented` / `leased`). Tell us if lease means something specific (e.g. multi-year, commercial). |
| 6 | Budgets compare prices with different payment frequencies. | Changed with approval in Section 5: same currency only; rent is compared per year and shown as listed. Default currency NGN. |
| 7 | Owners and agents both verify, but only an `agents` table is listed. | `agents` holds the provider profile for both, with `provider_type`. |
| 8 | Sections 4 and 6 overlap: registration "through WhatsApp" precedes WhatsApp integration. | Section 4 builds services and APIs; Section 6 adds the WhatsApp flows on top. |

Primary references: Meta's
[business-scoped user IDs](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids/).
