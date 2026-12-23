# SECTION: 7, saved searches, matching and outbox

## Gate
**BLOCKED**: waiting for `scripts/verify-docker.sh` on a machine with Docker. The same run also
closes the Section 6 gate, which is still open.

## IMPLEMENTATION
- Saved searches: API (`/api/v1/saved-searches`) and chat ("Save search", "My alerts": read new
  matches, pause, resume, delete). At most 10 per person; an identical search is kept once.
- Matching: an approval or resume writes an outbox event in the same transaction. A worker in the
  API process records each match once; a failing event is retried up to 5 times.
- Not matched: your own listing, paused searches, suspended accounts. Listings that stop being
  public are no longer shown or counted.
- Consent: recorded when saving or resuming in the chat; "stop" revokes it and pauses all searches.
- Migration `0006`.

## TEST RESULTS
- 418 backend tests on Python 3.13 and 3.12, 96% coverage; 3 Playwright tests; lint, format,
  types and dependency audits clean (the one existing Pillow ignore remains).
- One test runs every search filter through both search and matching and requires equal results.
- 32 deliberate faults in the new code; the tests caught all of them after one added case.
- The verification script's application checks pass natively, including a new matching check.
  The Docker run itself has not happened. GitHub Actions has never run.

## LIMITATIONS
- **No alerts are sent.** The frequency is stored but nothing uses it until Section 8.
- Only listings approved or resumed after saving are matched, not existing ones.
- Reinstating a suspended account or provider makes listings public again without rematching them.
- An event that fails 5 times stays `failed`: visible in logs and the database, no retry command.
- Matching has not been load tested. Matches are never purged.
- Still open from Section 6, not in approved scope: seekers cannot contact a lister; owners and
  agents cannot list by chat.

## SECURITY
- Saved searches are private: another user, including an administrator, gets 404.
- Shared locations are stored rounded to about 100 m. Matches expose only public listing fields.
- Searches saved through the web API record **no** WhatsApp consent. Section 8 must send only
  where an unrevoked consent exists.

## NEXT ACTION
Run the Docker check. Then Section 8 (Celery, templates, alerts, digests, retries), on approval.
