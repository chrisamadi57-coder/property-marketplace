# Version and tooling decisions (2026-12-23)

Exact versions live in `backend/requirements*.txt` (hash-locked) and
`frontend/package-lock.json`.

| Component | Pin | Reason |
|---|---|---|
| Python | 3.13 image; tested on 3.12 and 3.13 | Brief requires 3.12+ |
| SQLAlchemy | 2.0.59 | Brief specifies 2.0; 2.1 exists but was not adopted |
| redis-py | 8.2.1 | Within the range kombu 5.7 (Celery 5.7) accepts, checked ahead of Section 8 |
| Node | 24 LTS | Next.js 16 needs >= 20.9 |
| Next.js / React | 16.5.3 / 19.3.1 | Current stable at the time |
| TypeScript | 6.0.3 | typescript-eslint supports < 6.1, so not 7.x |
| ESLint | 9.39.5 | eslint-plugin-react (via eslint-config-next) does not accept 10 |
| PostgreSQL / PostGIS | postgis/postgis:18-3.6 | Brief requires 18 |
| Redis | 8.12.2 | Same version locally and in Compose |

`shadcn/ui` brings `@base-ui/react`, `class-variance-authority`, `cn` and (build-time)
`shadcn`, `tw-animate-css`. Tooling added: ruff, mypy, pytest-cov, pip-audit (CI only).
Added in Section 2: Alembic 1.20.1 (migrations), argon2-cffi 25.1.0 (Argon2id password
hashing), email-validator 2.4.0 (required by Pydantic `EmailStr`).

Section 2 creates only the identity tables; each later table is added by its section's migration.

Added in Section 3: boto3 1.45.7 (S3 API, presigned URLs), Pillow 13.0.0 (image validation and
re-encoding), python-multipart 0.0.37 (uploads), SeaweedFS 4.59 (local and test object store; the
MinIO images were not used because their current tags could not be confirmed). Production target
remains Cloudflare R2; **it has not been tested.** boto3 calls run in threads.

**Open advisory:** CVE-2026-137940 (Pillow 13.0.0, `ImageMath` divide/modulo crash) has no fixed
release. The app does not call `ImageMath` and decodes only JPEG, PNG and WebP. CI ignores exactly
this ID; recheck whenever dependencies are updated.

Added in Section 6: httpx 0.29.0 as a runtime dependency (Cloud API calls; already used by tests).
Graph API version v27.0, the latest reported on 2026-12-23; override with `WHATSAPP_API_VERSION`.

Deferred until used: Celery (S8), Sentry (S10).

Image tags are pinned but not digest-pinned (Section 10).
