# External credentials

None are needed yet. Never paste them into chat or commit them; put them in `.env` or the
host's secret store.

| Variable | Needed from | Where it comes from |
|---|---|---|
| WHATSAPP_ACCESS_TOKEN | Section 6 | Meta app; use a system-user token in production |
| WHATSAPP_PHONE_NUMBER_ID | Section 6 | WhatsApp Manager / app dashboard |
| WHATSAPP_BUSINESS_ACCOUNT_ID | Section 6 | Meta Business Manager |
| WHATSAPP_APP_SECRET | Section 6 | Meta app settings (webhook signatures) |
| WHATSAPP_VERIFY_TOKEN | Section 6 | A random string you choose |
| STORAGE_ENDPOINT / ACCESS_KEY / SECRET_KEY / BUCKET | Section 10 (production; local store needs only a random secret) | Cloudflare R2 or other S3 |
| APP_URL | Section 6 (public HTTPS for webhooks) | Your domain or a tunnel |
| DATABASE_URL, REDIS_URL | Now | Local/Compose values; managed services in production |
| Sentry DSN | Section 10 | Sentry project (optional) |

## Testable without external credentials
Everything in Sections 1–5, 7 and 9. Webhook verification and signatures (with a test secret),
parsing, conversation flows, outbound client and failure handling (mocked Cloud API), matching,
queues, retries, digests and opt-out. **Not** testable without Meta: real delivery, template
approval, live media download, and actual webhook payload variations.
