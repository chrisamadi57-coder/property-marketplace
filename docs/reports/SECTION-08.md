# SECTION: 8, Celery, templates, alerts, digests and retries

Date: 2026-12-23. **COMPLETION STATUS: PASS** (Docker check passed 2026-12-23)

## Gate
`bash ./scripts/verify-docker.sh` ended with `Docker gate passed.` on 2026-12-23, including a
real Celery worker queuing an alert. That run also exposed a quoting bug in the script's own
`query` helper (SQL string quotes were stripped; fixed afterwards by passing the SQL via an
environment variable, and checked with `bash -n` and a mocked `query`). **Nothing has been
exchanged with Meta.**

## IMPLEMENTATION
- Alerts for new matches: as they come, or daily/weekly summaries due at 08:00 Lagos time.
- One message per person per run; a match is announced once, even if runs overlap.
- Consent is checked when queueing and again before sending; "stop" or the "Stop alerts" button
  ends them.
- After 24 hours of silence an approved template is used, if configured; otherwise matches wait.
- Sending reuses the Section 6 queue: retries when the message was not accepted, no repeat when
  the outcome is unknown.
- Celery `worker` and `beat` services: alerts every minute, listing expiry every 10 minutes.
- "My alerts" now works from any point in the chat.
- Migration `0007`. New dependency: `celery[redis]` 5.7.0 (moves `python-dateutil` to 2.9.0).

## TEST RESULTS
- 443 backend tests on Python 3.13 and 3.12, 96% coverage; 3 Playwright tests; lint, format,
  types and dependency audits clean (the one existing Pillow ignore remains).
- 19 deliberate faults in the new code; the tests caught 17. The other two were in duplicate
  safeguards: an extra row lock (removed) and a second 24-hour check (kept).
- The verification script's application checks pass natively with a real Celery worker and beat.
  The API image builds and the compose file parses.
- Docker gate: PASSED on 2026-12-23 (`Docker gate passed.`), all services healthy, non-root checks
  passed, and the scheduled worker queued an alert for a new match.

## LIMITATIONS
- No real alert has been sent; the template has not been submitted to Meta.
- A failed alert is not sent again; the matches stay under "My alerts".
- Matches older than 8 days are never announced.
- No limit on how many "as they come" alerts a person gets per day; no quiet hours.
- Only WhatsApp. Searches saved on the web API get no alerts (web and WhatsApp accounts are
  separate).
- Matching and message sending still run inside the API process.
- Not load tested: each run handles up to 500 people, one after another.
- No monitoring of the worker beyond its health check and logs; `beat` has none.

## SECURITY
- Alert text holds the person's search labels and counts, no addresses.
- Redis is now also the job broker; it stays password protected and bound to this machine.

## NEXT ACTION
Section 9 (admin and agent dashboards), on approval.
