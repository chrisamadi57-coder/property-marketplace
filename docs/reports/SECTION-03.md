# SECTION: 3, Property and listing management

Date: 2026-12-23. **COMPLETION STATUS: PASS**

All Section 3 tests pass. The changed Docker stack (object store, bucket setup, migration `0002`)
was verified on real Docker by the project owner, whose output ended with `Docker gate passed.`

## Gate
| Check | Result |
|---|---|
| Properties: create, read, update, remove | PASS |
| Listings: lifecycle, every status/action pair | PASS |
| Only the owner can change a property, listing or photograph | PASS |
| Only approved, available listings from verified, active providers are public | PASS |
| Upload validation, private storage, signed links, clean-up (real S3-compatible server) | PASS |
| Concurrency: one open listing per property; photograph limit | PASS |
| Migrations (up, down, no drift) | PASS |
| Docker stack (run by the project owner under WSL) | PASS |

## IMPLEMENTATION
**Features:** properties with shared Nigerian locations and a database-derived map point; listings
(rent, sale, lease) with a single state machine, pause, expiry and close; photograph upload,
ordering and deletion; public listing view; `init-storage` and `purge-media` commands.

**Created:** `app/modules/{locations,properties,media,listings}/`, `app/core/validation.py`,
`migrations/versions/0002_properties.py`, five test files and a test helper.

**Modified:** `main.py`, `models.py`, `cli.py`, `core/{config,errors,http}.py`,
`migrations/env.py`, requirement files, `docker-compose.yml`, `verify-docker.sh`, CI,
`.env.example`, test fixtures, docs.

**Decisions**
- A property is the physical thing; a listing is one offer of it. Photographs belong to the property.
- Editing anything already reviewed (listing, property or photographs) sends it back to review.
- Uploads go through the API, not directly to storage, so no unchecked file is ever stored.
- Every writer locks the property, then its listings.
- SeaweedFS locally; R2 in production (not yet tested).

## TEST RESULTS
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| Backend (fresh clone, Python 3.13; also 3.12) | 241 | 241 | 0 | 0 |
| Playwright | 3 | 3 | 0 | 0 |

Backend coverage: 95% (lines and branches). ruff, mypy, ESLint, tsc and the Next.js build pass.
GitHub Actions has never run.

**Mutation check:** 19 protections were removed one at a time. 15 were caught at once. Two real test
gaps (photograph-limit lock, clean-up after a failed upload) got new tests, which then caught them.
Two are redundant second layers that nothing can observe: the suspended-listing freeze (the state
machine also refuses) and the signature check (Pillow is also restricted to the declared format).

**Docker:** the backend image builds under Podman and `init-storage` runs from it against the store.
The store image's healthcheck works and it refuses anonymous access. Compose validates the file.
The new media checks in `verify-docker.sh` pass against natively running services.
The full Compose stack was run by the project owner: all services healthy; migration, login,
private photograph storage, publication rules, non-root containers and recovery from Redis and
PostgreSQL outages all passed.

For your own stack, add a `STORAGE_SECRET_KEY` line to `.env` (value from `openssl rand -hex 24`).

## ISSUES
| Problem found | Root cause | Fix |
|---|---|---|
| Location insert would have failed at run time | list passed as the constraint argument | caught by mypy; fixed |
| `?status=approved` returned lapsed listings | filter used the stored status | filter by effective status; tested |
| Migration drift check errored | reflection did not know `geography` | type registered for Alembic |
| Store's S3 gRPC port listened on all interfaces | follows the S3 bind address | store moved to its own Compose network |

One existing test changed: the "every route needs authentication" sweep now lists the public listing
route as public and substitutes real UUIDs for the new path parameters.

**Limitations**
- Nothing can approve a listing or verify a provider until Section 4. Tests and the Docker script
  set those values directly in the database.
- A signed photograph link keeps working until it expires (1 hour), even if the listing is hidden.
- Expiry is applied when a listing is read or changed; there is no scheduler yet (Section 8).
- No limit on how many properties or listings a provider creates.
- HEIC (iPhone originals) is not accepted.
- Readiness does not check storage.
- `purge-media` is run by hand.

## SECURITY
**Checked by tests:** cross-user access (including another property's image ID); extension and
content mismatch, damaged files, oversized pixel counts; size limits including chunked bodies;
EXIF/GPS and appended data removed; client filenames never used; unsigned and altered links refused;
upload rate limit; street address and exact coordinates absent from the public view; status and
verification fields cannot be set by clients.

**Vulnerabilities**
- **CVE-2026-137940** (Pillow 13.0.0): a crash in `ImageMath` divide/modulo. No fixed release
  exists. The app never calls `ImageMath` and accepts no TIFF, so it is not reachable. CI ignores
  this one ID; remove the exception when a fix ships. Downgrading would reintroduce worse flaws.
- `npm audit`: none found.
- The local store's internal APIs are unauthenticated; they are bound inside its container, except
  S3 gRPC, which only the API's network can reach. It is for development, not production.
- Image decoding runs inside the API process. A separate sandboxed worker would limit the damage of
  a future decoder flaw (consider in Section 8).
- Section 2 limitations (unverified emails, no password reset) still apply.

## NEXT ACTION
Section 4 (verification and moderation) starts once you approve it.
