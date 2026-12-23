# SECTION: 4, Verification and moderation

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED**

All Section 4 tests pass. This section changes the Docker stack (migration `0003`, a second bucket,
storage settings, `verify-docker.sh`), and that stack has not run on real Docker.

## Gate
| Check | Result |
|---|---|
| Identity, business and listing-authority verification, kept separate | PASS |
| Documents are private; only the owner and administrators can read them | PASS |
| Listing approve, reject, suspend, reinstate | PASS |
| Unverified or suspended providers cannot be published | PASS |
| Stale reviews and concurrent decisions are refused | PASS |
| User reports | PASS |
| Every administrator decision and document view is audited | PASS |
| Migrations (up, down, no drift) | PASS |
| Docker stack | **NOT RUN** |

## IMPLEMENTATION
**Features:** document upload and download; verification requests and decisions; listing review
queue; approval with a 90-day lifetime; suspension; user reports; audit log reading.

**Created:** `modules/agents/{documents,documents_models,documents_schemas,verification,
verification_router}.py`, `modules/moderation/{models,schemas,service,router}.py`,
`migrations/versions/0003_verification.py`, three test files.

**Modified:** listings, properties, agents and media modules; `config.py`, `http.py`, `main.py`,
`models.py`, `cli.py`; existing tests; `docker-compose.yml`, `verify-docker.sh`, CI,
`.env.example`, docs.

**Decisions (the first three were agreed defaults)**
- Approved listings expire after 90 days (`LISTING_LIFETIME_DAYS`) and can be resubmitted.
- A verified identity is required to publish. Listing authority is shown separately and does not
  block publishing.
- Documents are PDF, JPEG or PNG, visible only to their owner and administrators.
- A decision names what was reviewed (document ids or listing version).
- Renaming a business, moving a property or changing rent/sale/lease removes the related badge.
- While a property has a suspended listing, none of its listings can be submitted or approved.
  This replaces the Section 3 database rule, which would have blocked some suspensions.

## TEST RESULTS
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| Backend (fresh clone, Python 3.13; also 3.12) | 310 | 310 | 0 | 0 |
| Playwright | 3 | 3 | 0 | 0 |

Backend coverage: 95% (lines and branches). ruff, mypy, ESLint, tsc and the Next.js build pass.
GitHub Actions has never run.

**Mutation check:** protections were removed one at a time. It exposed five weak tests (approval
beside a suspended listing, the two row locks, frozen documents, clean-up after a failed upload).
All were strengthened and now catch the removal.

**Test-environment incident:** during development the local object store ran out of volumes, which
made tests fail and made an early mutation run look better than it was. The store was rebuilt with
more capacity and everything was re-run. CI and Compose were given explicit capacity settings.

**Docker:** the backend image builds under Podman, Compose validates the file, and the new checks in
`verify-docker.sh` pass against natively running services. The full stack has **not** been run.

### To clear the block
`bash scripts/verify-docker.sh` → expect `Docker gate passed.` and exit code 0.

## ISSUES
| Problem | Root cause | Fix |
|---|---|---|
| Suspending a draft could crash on a database rule | suspended listings held the unique "open" slot | migration `0003`; rule moved to the service |
| Weak tests (above) | timing hid missing locks and checks | deterministic tests |

Changed existing tests: the sign-in sweep covers the new path parameters; the public provider check
includes `business_verified`; the storage fixture creates the documents bucket; the migration test
lists the new tables.

**Limitations**
- No screens yet; administrators use the API (dashboard: Section 9).
- Providers are not notified of decisions (Section 8); they see status and reason when they look.
- Reviewed documents cannot be deleted, and there is no retention or erasure process yet.
- Suspending a listing does not hide other listings of that property that are already live.
- Closing a report does not act on the listing; that is a separate step.
- Expiry is applied when a listing is read or changed; there is no scheduler yet.
- One administrator role: any administrator can make any decision.

## SECURITY
**Checked by tests:** other users cannot read, delete or attach documents; anonymous and direct
storage access refused; documents kept in a separate bucket and served as downloads with `nosniff`;
file type checks; pictures re-encoded; non-administrators refused on every admin route; no
self-reporting; report rate limit; status fields cannot be set by providers.

**Vulnerabilities and risks**
- **No malware scanning.** PDFs are stored unchanged and administrators open them on their own
  computers. Add scanning before real users upload documents.
- Identity documents are personal data under the Nigeria Data Protection Act 2023. Retention,
  erasure and encryption at rest need a decision before launch, with qualified advice.
- CVE-2026-137940 (Pillow) is still open and still not reachable, as described in Section 3.
- `npm audit`: none found.
- Administrator accounts have a password only; add a second factor before launch.

## NEXT ACTION
Run the Docker verification. Section 5 (search) starts only after it passes and you approve.
