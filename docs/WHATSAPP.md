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
- My alerts: saved searches with their new matches; pause, resume or delete. Alerts are not sent
  yet.
- `menu` starts again. `stop` ends the current flow, pauses all saved searches and withdraws
  consent.
- English only. Free text is read only for places, budgets and names.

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
