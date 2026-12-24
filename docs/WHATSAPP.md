# WhatsApp

## Try it without Meta
With the stack running:

```bash
docker compose exec api python -m app.cli chat --demo
```

This is the real chat flow against your database, in the terminal. Choose by number; type
`loc 6.45,3.47` to share a location. `--demo` adds made-up listings (Lekki, Ikeja, Surulere, Abuja) for that session only. Nothing about
the visit is kept. Refused in production.

## What the chat does
- First message: a welcome with **Find property** and **Register**.
- Find property: rent, buy or lease; place (typed or shared location); maximum budget; bedrooms;
  then 3 listings at a time.
- Register: looking, owner or agent; name; business name for agents.
- Save search: after results, choose how often; choosing records consent to be messaged.
- My alerts: saved searches with their new matches; pause, resume or delete.
- `menu` starts again. `stop` ends the current flow, pauses all saved searches and withdraws
  consent.
- English only. Free text is read only for places, budgets and names.

## Alerts
- "As they come" alerts are queued within about a minute. Daily summaries cover what was matched
  before 08:00 Lagos time; weekly ones, before Monday 08:00.
- One message per person covers all their searches. A match is announced once.
- Consent is checked when queueing and again before sending.
- The Celery `beat` service ticks and the `worker` service queues; the API sends.

### The template
WhatsApp allows ordinary messages only within 24 hours of the person's last one. After that an
approved template is needed. In WhatsApp Manager create one with:

- Name: `new_property_matches`
- Language: English (`en`)
- Body: `You have {{1}} new property matches for your saved searches. Reply "My alerts" to see
  them, or "Stop" to end these messages.`
- Sample value for `{{1}}`: `3`

Meta decides its category and may treat it as marketing, which affects price and delivery. Once
approved, set `WHATSAPP_ALERT_TEMPLATE=new_property_matches` in `.env` (and
`WHATSAPP_ALERT_TEMPLATE_LANGUAGE` if the code differs from `en`) and restart. Until then, alerts
reach only people who wrote within 24 hours; other matches wait, up to 8 days.

## How messages are handled
1. `POST /webhooks/whatsapp` checks `X-Hub-Signature-256` with the app secret, saves each message
   (repeats are ignored) and answers 200.
2. A worker inside the API process answers one person's messages in order. The reply and the new
   conversation state are saved together, then sent.
3. Refused or unreachable sends are retried up to 5 times. A send with an unknown result is marked
   `unknown` and not repeated. Nothing is sent more than 24 hours after the person's last message.

Saved webhook payloads are emptied after processing. Conversation messages are kept; there is no
deletion schedule yet.

## Testing with real WhatsApp
Not yet done. These steps follow Meta's usual setup; check them against Meta's current screens.

1. At developers.facebook.com create a business app and add WhatsApp. It provides a test number, a
   phone number ID and a temporary access token. Add your own phone as a test recipient.
2. Set in `.env`: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`
   (from the app's basic settings) and `WHATSAPP_VERIFY_TOKEN` (`openssl rand -hex 24`).
3. Restart: `docker compose up --build --wait`.
4. Give the API a public HTTPS address, for example `cloudflared tunnel --url http://localhost:8000`.
   This exposes the **whole API**, so use test data only and close the tunnel afterwards.
5. In the Meta app set the webhook URL to `https://<address>/webhooks/whatsapp`, enter the same
   verify token, and subscribe to the `messages` field.
6. Send "hi" to the test number.

Keep tokens in `.env` only. Photographs appear only when storage has a public HTTPS address (for
example Cloudflare R2); with the local store the listings arrive as text.
