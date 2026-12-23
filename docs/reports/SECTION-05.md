# SECTION: 5, Search

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED** (waiting for the Docker check)

The code and tests pass. The Docker stack changed (migration `0004`, one new setting, new checks), so
the section passes only after the project owner runs the script on real Docker:

```bash
bash ./scripts/verify-docker.sh
```

It must end with `Docker gate passed.`

## Gate
| Check | Result |
|---|---|
| Filter by rent/sale/lease, type, price, bedrooms and other details, location | PASS |
| Distance search from coordinates (default 5 km, maximum 50 km) | PASS |
| Only approved, available listings from verified providers are returned | PASS |
| Results and distances do not reveal an exact position | PASS |
| Sorting and pagination, stable between pages | PASS |
| Migrations (up, down, no drift) | PASS |
| Docker stack (run by the project owner) | **NOT RUN** |

## IMPLEMENTATION
**Feature:** `GET /api/v1/public/listings`, open to anyone, limited to 300 requests per minute per
client address. Parameters are listed in the README. No external account or paid service is used.

**Created:** `modules/search/{schemas,service,router}.py`, `migrations/versions/0004_search.py`,
`tests/integration/test_search.py`.

**Modified:** listing and property models and the public view (rounded coordinates are now computed
by the database), the shared definition of "public", `config.py`, `main.py`, Compose,
`.env.example`, `verify-docker.sh`, docs.

**Decisions**
- Rent is compared per year (monthly x 12); results show the price as listed.
- Filtering or sorting by price requires rent, sale or lease, and compares one currency (NGN unless
  stated).
- Place names must match exactly, ignoring letter case.
- Distance uses the position rounded to 3 decimal places (about 100 m), so repeated searches cannot
  narrow down the real address.
- Unknown parameters are rejected rather than ignored.

## TEST RESULTS
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| Backend (fresh clone, Python 3.13) | 323 | 323 | 0 | 0 |
| Backend (Python 3.12) | 323 | 323 | 0 | 0 |
| Playwright | 3 | 3 | 0 | 0 |

Backend coverage: 96% (lines and branches). ruff, mypy, ESLint, tsc and the Next.js build pass. The
backend image builds under Podman and Compose validates the file. The application checks in
`verify-docker.sh`, including the new search check, pass against natively running services. GitHub
Actions has never run.

**Mutation check:** 12 protections were removed one at a time. The tests now catch all of them. The
test for stable page order was too weak at first and was strengthened.

**Timing** (50,000 generated properties, about 40,000 public listings, median, this sandbox)
| Search | Time |
|---|---|
| Newest, no filters | 41 ms |
| Rent, price range and bedrooms | 19 ms |
| City and category | 8 ms |
| Sale, cheapest first | 29 ms |
| 5 km radius, nearest first (745 matches) | 141 ms |
| Page 500 | 107 ms |

These are single requests on synthetic data, not a load test. The distance search uses the spatial
index.

## LIMITATIONS
- No free-text search and no tolerance for spelling mistakes in place names.
- No search screen yet. This is the API that WhatsApp (Section 6) and saved searches (Section 7) use.
- Listings without a map position do not appear in distance searches.
- Listings in another currency are left out of price filtering and price sorting.
- At most 500 pages; results can shift if listings change while someone is paging.
- Behind a proxy, all visitors share one address and therefore one rate limit. This must be
  configured at deployment (Section 10).
- Migration `0004` rewrites the properties and listings tables. That is instant now, but would need
  a maintenance window on a large live database.

## NEXT ACTION
Run the Docker check and send the output. Section 6 (WhatsApp) starts after that and your approval;
its live tests need Meta test credentials, and business verification is worth starting now.
