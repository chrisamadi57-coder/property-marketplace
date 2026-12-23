# SECTION: 6, WhatsApp

Date: 2026-12-23. **COMPLETION STATUS: BLOCKED** (waiting for the Docker check)

The code and tests pass against a simulated WhatsApp. The Docker stack changed (migration `0005`,
WhatsApp settings, a new runtime library, new checks), so the project owner needs to run:

```bash
bash ./scripts/verify-docker.sh
```

It must end with `Docker gate passed.` **No message has been exchanged with Meta.**

## Gate
| Check | Result |
|---|---|
| Webhook verification and signature checking | PASS |
| Repeated deliveries answered once; one person's messages answered in order | PASS |
| Guided search by type, place or shared location, budget and bedrooms | PASS |
| Registration as seeker, owner or agent | PASS |
| Sending failures: safe ones retried, uncertain ones not repeated, 24-hour window kept | PASS |
| Migrations (up, down, no drift) | PASS |
| Docker stack (run by the project owner) | **NOT RUN** |
| Live test with real WhatsApp | **NOT RUN** (needs Meta test credentials) |

## IMPLEMENTATION
**Features:** `GET`/`POST /webhooks/whatsapp`; a guided chat; a send queue with retries; delivery
reports; a terminal version of the chat (`python -m app.cli chat --demo` adds unsaved sample listings).

**Created:** `modules/whatsapp/` (webhook, payload reading, client, service, worker),
`modules/conversations/` (flow, messages, budget reading, terminal chat),
`migrations/versions/0005_whatsapp.py`, `tests/integration/test_whatsapp.py`, `docs/WHATSAPP.md`.

**Modified:** `config.py`, `main.py`, `http.py`, `cli.py`, `models.py`, the users service, Compose,
`.env.example`, requirements (httpx), `verify-docker.sh`, docs.

**Decisions**
- Menus and buttons, English only, no AI or paid service.
- PostgreSQL is the queue and the worker runs inside the API, so there is no new service.
- People are identified by WhatsApp's user ID, because a phone number is not always provided.
- A contact gets a seeker account on the first message; a seeker can register as owner or agent.
- Shared locations are stored rounded to about 100 m.

## TEST RESULTS
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| Backend (fresh clone, Python 3.13) | 393 | 393 | 0 | 0 |
| Backend (Python 3.12) | 393 | 393 | 0 | 0 |
| Playwright | 3 | 3 | 0 | 0 |

Backend coverage: 94% (lines and branches). ruff, mypy, ESLint, tsc and the Next.js build pass. The
backend image builds under Podman and starts the application; Compose validates the file. The
application checks in `verify-docker.sh` pass against natively running services. GitHub Actions has
never run.

**Mutation check:** 21 protections were removed one at a time. The tests now catch all of them; the
check for very old messages was too weak at first and was strengthened.

## LIMITATIONS
- **Owners and agents who register on WhatsApp cannot list property yet.** Their account has no
  password, so they cannot use the API, and listing by chat is not built. The chat says so.
- A WhatsApp account and a web (email) account for the same person are separate.
- People cannot yet contact the lister from a result. There is no enquiry step.
- There is no operator screen for conversations or failed messages.
- If a person changes their phone number, WhatsApp gives them a new ID and they start afresh.
- A message that keeps failing for an internal reason is dropped after 5 attempts.
- Meta's message formats were taken from its documentation and summaries of it; real payloads may
  differ. Only the live test can show that.

## SECURITY
**Checked by tests:** unsigned or altered requests refused; other phone numbers' events ignored; body
size limited; per-person rate limit; message text kept out of error logs; saved payloads emptied
after processing; the access token is only sent over HTTPS in production.

**Open before real users**
- Conversation messages, phone numbers and names are personal data with no retention or deletion
  schedule yet (Nigeria Data Protection Act 2023).
- The welcome message gives a one-line data notice. A proper privacy notice is needed.
- Earlier items still apply (document scanning, administrator second factor, Pillow advisory).

## NEXT ACTION
Run the Docker check. Before Section 7, please decide how owners and agents should list property,
and whether seekers should be able to contact them from the chat.
