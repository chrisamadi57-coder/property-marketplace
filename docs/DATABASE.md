# Database design

**Implemented:** migration `0001` (`users`, `agents`, `user_sessions`, `audit_logs`, PostGIS) and
`0002` (`locations`, `properties`, `listings`, `property_images`), `0003` (`agent_documents`,
`reports`). Every other table below is still
design only and arrives with its section.
Schema changes are made only through Alembic (`backend/migrations`).

Conventions: UUID primary keys (`uuidv7()`, native in PostgreSQL 18); `created_at`/`updated_at`
as `timestamptz` in UTC; money as `numeric(14,2)` + `currency char(3)`; status columns as text
with `CHECK` constraints (easier to evolve than native enums). The PostGIS extension is created
by the first migration.

```
users 1─0..1 agents 1─* agent_documents
users 1─* properties 1─* listings *─1 agents
locations 1─* properties;  properties 1─* property_images;  listings *─* property_images
users 1─* conversations 1─* conversation_messages
users 1─* saved_searches 1─* listing_matches *─1 listings
listing_matches *─0..1 notification_deliveries
```

## Required tables

| Table | Main columns | Constraints and indexes |
|---|---|---|
| users | whatsapp_user_id?, phone_e164?, email?, password_hash?, display_name, role, status | unique on each identifier where not null; CHECK at least one identifier; role in seeker/owner/agent/admin |
| agents | user_id, business_name?, identity_status, business_status (verified_at/by: Section 4) | unique user_id; statuses unverified/pending/verified/rejected/suspended; index identity_status |
| agent_documents | agent_id, kind, storage_key, mime, size, sha256, status, reviewed_by, reviewed_at | unique storage_key; private bucket only; index (agent_id, status) |
| locations | state, lga, city, neighbourhood? | unique on normalised (state, lga, city, neighbourhood) NULLS NOT DISTINCT |
| properties | created_by, location_id, category, street_address?, geo geography(Point,4326), bedrooms?, bathrooms?, toilets?, parking_spaces?, furnishing?, condition?, amenities text[] | GiST(geo); GIN(amenities); index (location_id, category); non-negative CHECKs; bedrooms null for land |
| listings | property_id, provider_id, title, description, transaction_type, price, currency, payment_frequency, status, paused_at?, authority_status, published_at?, expires_at?, rejection_reason?, version | CHECK price > 0; one open listing per (property_id, transaction_type) via partial unique index; partial index for public search (transaction_type, currency, price) where approved and not paused |
| property_images | property_id, storage_key, thumbnail_key?, mime, size, width, height, sha256, position, status | unique storage_key; unique (property_id, position) deferrable; soft delete, object removed by job |
| conversations | user_id, state, context jsonb, last_inbound_at, version | unique user_id; `version` for optimistic locking |
| conversation_messages | conversation_id, direction, wa_message_id?, type, payload jsonb, status | unique wa_message_id; index (conversation_id, created_at) |
| saved_searches | user_id, transaction_type, category?, location_id?, centre geography?, radius_m?, min/max_price?, currency, payment_frequency?, min_bedrooms?, min_bathrooms?, condition?, preferences jsonb, frequency, status | CHECK min <= max; centre and radius together; status active/paused/deleted; index (status, transaction_type); GiST(centre) |
| listing_matches | saved_search_id, listing_id, matched_at | **unique (saved_search_id, listing_id)** |
| notification_deliveries | user_id, kind, dedupe_key, channel, template_name?, status, attempts, next_attempt_at, wa_message_id?, error_code?, sent_at?, delivered_at?, read_at? | **unique dedupe_key** (instant: user+listing, so overlapping searches alert once); unique wa_message_id; index (status, next_attempt_at) |
| webhook_events | provider, event_key, payload jsonb, received_at, processed_at?, attempts, status | unique (provider, event_key); partial index on unprocessed |
| reports | listing_id, reporter_id, reason, details, status, resolved_by?, resolved_at? | one open report per (listing_id, reporter_id); index status |
| audit_logs | actor_id?, action, entity_type, entity_id, before jsonb, after jsonb, reason? (actor null = command line) | append-only (trigger blocks UPDATE/DELETE); index (entity_type, entity_id, created_at) |

## Proposed additional tables
`user_sessions` (hashed token, expiry, revoked_at), `saved_listings` (unique user+listing),
`enquiries` (seeker, listing, status), `notification_consents` (append-only opt-in/out history
with source message), `outbox_events` (type, payload, dispatched_at), and
`notification_delivery_matches` (which matches a digest or alert covered).

## As built in Section 3
- `locations.key` is a unique, case-folded `state|lga|city|neighbourhood`.
- `properties.latitude/longitude` are stored; `geo` is generated from them by the database and
  GiST-indexed. Removal is soft (`deleted_at`).
- Photographs belong to the property and are shown by each of its listings.
- `uq_listings_one_open_per_property`: one listing per property and transaction type among
  pending_review and approved. Drafts and history are unlimited. While any listing of a property is
  suspended, none can be submitted or approved (enforced in the service since migration `0003`).
- `property_images`: `ready` (false while uploading), `deleted_at`, `purged_at` (objects confirmed
  removed). Order changes are serialised by a lock on the property.
- Writers lock the property first, then its listings.
- The partial index for public search arrives with Section 5.

## As built in Section 4
- `agent_documents`: files in a separate private bucket; `listing_id` only for listing authority;
  reviewed documents are kept with reviewer, time and note.
- `reports`: one open report per reporter and listing.
- Verification states (identity, business, listing authority): unverified -> pending -> verified or
  rejected; suspended from any state, reinstated to unverified. Renaming a business, moving a
  property or changing the transaction type returns the related check to unverified.

## As built in Section 5
Migration `0004` adds `properties.public_latitude`, `public_longitude` (rounded to 3 places) and
`geo_public` (a geography point made from them), all computed by the database, and
`listings.annual_price` (the price per year). Indexes: GiST on `geo_public`; partial indexes on
approved, unpaused listings for newest-first and price order.

## As built in Section 6
Migration `0005` adds `webhook_events` (unique on provider and event key; payload emptied once
processed), `conversations` (one per user) and `conversation_messages` (outbound rows are the send
queue). A `seq` identity column gives the processing and sending order.

## As built in Section 7
Migration `0006` adds `saved_searches` (criteria as columns; unique per user by a fingerprint),
`listing_matches` (unique per search and listing), `outbox_events` (written in the same
transaction as an approval or resume) and `notification_consents` (one row per grant; revoking
stamps it).

## As built in Section 8
Migration `0007` adds `listing_matches.alerted_at` (set when an alert naming the match is queued;
existing matches are stamped so they are not announced) and `conversation_messages.alert_count`
(set on alerts only; these need consent at send time).

## Listing states
```
draft -submit-> pending_review -approve-> approved -close-> rented | sold | leased
                      |                      |-expire-> expired -submit-> pending_review
                      '-reject-> rejected    '-content change-> pending_review
```
Editing a rejected or expired listing returns it to draft. An administrator can suspend any listing
that is not closed; reinstating returns it to draft. `withdraw` returns pending or approved to draft.

## Verification is four separate facts
Identity (`agents.identity_status`), business (`agents.business_status`), listing authority
(`listings.authority_status`) and physical property inspection (not offered in the MVP; the UI
must never imply it).

## Deletion policy
Users, providers and listings are deactivated, not deleted (`RESTRICT` on their references).
Saved-listing rows and sessions cascade with their parent. Properties and images are soft
deleted so that stored files can be removed reliably; never-published draft listings may be deleted. Audit rows never cascade;
`actor_id` is kept. Erasure requests anonymise the user row and delete identity documents.
