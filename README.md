# Operon: B2B procurement matching

Buyers post a request for goods or a service. Operon filters suppliers by the buyer's reach, then ranks the survivors by category fit, capacity and rating. Suppliers bid, the buyer picks one. Buyers can subscribe ($99/month plus usage, Stripe test mode) and receive a 300-credit Stripe credit grant.

Stack: React (frontend), FastAPI (backend), MongoDB, Anthropic Python SDK, Stripe.

## How matching works

1. **Reach filter first.** `radius` uses haversine distance between buyer and supplier coordinates. `city`, `region`, `country`, `countries` compare supplier fields. `global` passes everyone.
2. **Category must hit.** A goods request only looks at the supplier's `offers.goods_categories`, a service request only at `offers.service_categories`.
3. **Score (0-100):** category up to 50, capacity up to 20 (supplier capacity vs `quantity_or_hours`), rating up to 30. Code: `backend/matching.py`.

Request fields: `type` (goods or service), `scope` (specs or scope of work), `quantity_or_hours`, `target_price` (USD, set by buyer), `reach`, buyer coordinates (`buyer_latitude`, `buyer_longitude`). Supplier fields: `offers`, `city`, `region`, `country`, `latitude`, `longitude`, `capacity`, `rating`.

Seed data: 15 suppliers (UK, US, Germany, France, Netherlands, China, Singapore, Japan, South Korea), goods and services, inserted at startup. Ratings and capacities are made-up demo values.

## Sealed bids, award, audit log

**Sealed bids.** A bid is stored with a random salt. The public fingerprint is `sha256` of the compact JSON array `["operon-bid-v1", contract_id, supplier_id, amount_in_cents, timeline, notes, salt]` (UTF-8). Until the request's `close_at`, no API response, buyer or supplier included, contains the amount, timeline, notes or salt. At close the server marks bids revealed and exposes them. The **Verify** button on the bids page recomputes every hash in the browser (WebCrypto) and compares it with the fingerprint published before close; `GET /api/contracts/{id}/verify-bids` does the same server-side. Bids after close are rejected (409). Requests close lazily on read and via a sweep (`OPERON_CLOSE_SWEEP_SECONDS`, default 30). The buyer also has a "Close now (demo)" button.

**Encrypted at rest.** Amount, timeline, notes and salt are stored only inside one AES-256-GCM blob (`enc`) per bid, bound to the bid by its AAD. The key comes from `OPERON_SEALED_KEY` (64 hex chars; generate with `python -c "import secrets;print(secrets.token_hex(32))"`) and is never stored in the database. Without a valid key the server refuses bids (503) instead of storing them in the clear. The database never holds a sealed amount in plaintext before reveal. Lose the key and unrevealed bids are unreadable; revealed amounts and salts are also in the public `reveal` chain event.

Limit: the running server holds the key, so whoever controls the server process can still decrypt. Encryption protects against database dumps, backups and DB-only access, not against the operator of the app server. Sealing protects bidders from the buyer, other suppliers and the API, not from that operator.

## Services

A request with `type: "service"` uses `quantity_or_hours` as **hours**, matches only suppliers whose `offers.service_categories` fit (goods-only suppliers never match, whatever their location), then applies the same reach filter (radius with haversine, city, region, country, countries, global). Market ranges for services are per hour, so AI price suggestions multiply by hours. Emails and the invite page say "hours". Sealed bids, award, fee, invoice and the chain work the same as for goods. `python scripts/demo_e2e.py --path service` runs one end to end.

## Approved outreach (emails)

1. The buyer sees the **proposed provider list** (the matched suppliers, with masked contact address, opt-out status, already-contacted status). Reading it sends nothing.
2. The buyer ticks providers and presses **Approve and send**. Only providers on the proposed list can be approved. Outreach is only possible while round 1 is open.
3. At most **one email per provider per request** (a unique index claims the slot before sending, so retries and double clicks cannot send twice; a failed send is not retried automatically). Each email has an **opt-out link** (`List-Unsubscribe` header too). The page opens on GET without changing anything; the button POSTs. Opt-outs are per email address, global, and checked at send time. An opted-out address gets no further email and its old bid links stop working.
4. Each email has a **one-time bid link** (`/invite/<token>`). No account needed. One link = one sealed bid, same fingerprint scheme. Only the SHA-256 of the token is stored (except when the email is shown on screen, where the buyer sees the same link the provider would).
5. **Allowlist:** `OPERON_EMAIL_ALLOWLIST` (comma separated) is enforced only when it is set: then mail goes only to those addresses and anything else is refused with `blocked_not_allowlisted`. Empty or unset means no restriction.
6. **No key set:** nothing is sent. Each email is shown on screen on the bids page (and stored for the buyer) so you can open the link yourself.
7. Every approval, send, skip and opt-out is a chain event. The chain holds no address, name or token: only `provider_ref = sha256(contract:supplier)[:16]` and the first 16 hex chars of the token hash.

Seed suppliers have no contact address. The demo reset (below) maps them onto your allowlisted inboxes so outreach can be tested without contacting anyone real. Several seed providers can share one inbox, and an opt-out applies to the address, so after testing opt-out use the reset to clear it.

## Best-and-final round

After the reveal the buyer may open **one** extra round (once, 30 seconds to 30 days). Only round-1 bidders can bid. Every round-1 bidder gets the same notice: the request spec, the new close time, the number of round-1 bidders and the lowest round-1 amount. The notice is built once, hashed, and `round_open` in the chain stores the notice and its hash. Bidders get an identical in-app message and, if they have an allowlisted address, an identical email (only the two personal links differ). Round-2 bids are sealed, encrypted and fingerprinted exactly like round 1. Round-1 results stay public while round 2 is sealed. The buyer may award any revealed bid, from either round. Close, reveal and award in round 2 are chain events with a `round` field.

## Outside anchor

When a round is revealed, the server emails the **chain head hash at that moment** (the reveal event's number and hash) to the buyer and to every real bidder. The buyer's email lists all fingerprints; each bidder's email carries only their own fingerprint receipt (fingerprints are public anyway). Keep these emails: if the chain later shows a different hash at that event number, the log was altered, including by the operator. Each anchor email is sent once per recipient and round (`anchor_email` chain events). Same allowlist and opt-out rules; with no email key the anchors are shown on screen. `POST /api/contracts/{id}/anchors/retry` retries failed ones. Simulated bidders get nothing.

## Demo reset

```bash
cd backend && OPERON_DEMO_MODE=true python demo_reset.py --yes
```

Wipes requests, bids, matches, awards, chain, outreach, opt-outs, anchors, inbox, activity and usage rows, and every non-admin non-seed user. Re-seeds the 15 suppliers, maps their contacts onto `OPERON_EMAIL_ALLOWLIST`, and creates **two buyers** (the first two allowlist addresses, otherwise `demo.buyer1@example.com` and `demo.buyer2@example.com`; sign in with those emails). Keeps admins and Stripe webhook idempotency records. Does not touch Stripe: customers and invoices created earlier remain there. The admin dashboard has a **Reset demo** button doing the same. Both refuse unless `OPERON_DEMO_MODE=true`, the CLI also needs `--yes`, and the button needs an admin. Because demo login lets anyone pick the admin role, never set `OPERON_DEMO_MODE=true` on anything with real data.

**AI firewall.** `backend/ai_firewall.py` builds prompts from whitelisted fields only. The buyer price suggestion gets the public request spec, a public market range and past awards on *other* requests. The supplier bid suggestion gets the public request spec, that supplier's own cost and margin, and the public range. Before every call a runtime guard checks the prompt against the buyer's target price, all sealed amounts, salts, fingerprints and notes, and refuses to call the model on a hit. `tests/test_sealed.py` captures the prompts and fails if any of those values appear. Market ranges are demo values in `backend/seed.py`, not real market data.

**Award.** After reveal the buyer picks a winner and enters a PO number and tax ID (both required). This creates a contract record, notifies losing suppliers in their in-app inbox, and creates a Stripe invoice for the award fee: 1% of the awarded amount, capped at $500, net 30, PO number and tax ID as invoice custom fields. The invoice is finalized, not emailed. If Stripe fails the award still stands and the invoice can be retried (`POST /api/awards/{id}/invoice`). Awards to a "Simulated supplier" bid are allowed and labelled, so the demo can run end to end.

**Audit log.** Every request event (request, outreach, bid, close, reveal, round_open, anchor email, award) is appended to a per-request hash chain: each hash covers the previous hash. `/chain/{contract_id}` (no login) recomputes the whole chain and shows whether it is intact, plus the head hash. It also cross-checks bid fingerprints in the chain against the stored bids. Limit: this detects edits and deletions by anyone who does not rebuild the chain. The operator could recompute it, so the outside-anchor emails (below) are your external copy of the head hash at each close. Without them there is no external anchoring.

**Trust card.** Only checks that really ran are shown, with run time: inside reach, offers the category, bid matches fingerprint (after reveal), chain intact. Awards recorded on Operon is a count, not a badge. Licences, insurance, sanctions screening, company registration and similar are listed as "unverified". Ratings are self-declared or demo values and labelled so.

## Deploy

Health: `GET /api/health` (also `/health`) returns 200 with `status`, Mongo reachability and whether Stripe/Anthropic are configured (never the keys); 503 if Mongo is unreachable.

Start command (also in `Procfile`):

```bash
cd backend && uvicorn server:app --host 0.0.0.0 --port ${PORT:-8001}
```

Set the env vars above plus `COOKIE_SECURE=true` behind HTTPS, and build the frontend with `REACT_APP_BACKEND_URL=<backend url>`. Demo login has no passwords, so do not expose this as a real service.

## Demo script (about 5 minutes)

Scripted version: `python scripts/demo_e2e.py http://localhost:8001 [--path goods|service|both]` (checks each step and exits non-zero on failure). The server needs `OPERON_SEALED_KEY`; for the outreach step run the reset first with `OPERON_EMAIL_ALLOWLIST` set.

1. Sign in as a supplier ("Demo Steel", offers Steel & Metals, Sheffield 53.38 / -1.47, unit cost 60, margin 15). Open a second browser profile and do the same as a second supplier.
2. Sign in as a buyer. Create a request: goods, Steel & Metals, 500 units, target price 40000, Manchester, radius 200 km, close in 1 hour. Open it: the matched suppliers appear.
3. Back as each supplier, bid (try "AI bid suggestion" first). The bid shows only a fingerprint. As the buyer, confirm the bids page shows fingerprints, no amounts.
4. As an admin press **Simulated supplier** once, then **Close now and reveal (demo)**. Amounts appear. Press **Verify**: every row says "hash matches". A bid submitted now is rejected.
5. Pick a winner, enter a PO number and tax ID, press **Award**. The contract record shows the fee (1%, cap $500, net 30) and the Stripe invoice id (needs a Stripe test key, otherwise "not created" with a retry button). The losing supplier's inbox shows the notice.
6. Open "the tamper-evident event log": chain intact, events request, bid, close, reveal, award.
7. Service variant: post a service request (Logistics & Freight, 120 hours, radius 300 km). Only service providers in reach match. In "Proposed providers to contact" tick providers and press Approve and send (shown on screen without an email key). Open an emailed bid link in a private window and bid without an account. Close, then **Open round 2**, bid again as the round-1 bidders, close, verify, award.
8. Reset between runs: `OPERON_DEMO_MODE=true python demo_reset.py --yes`, or the admin "Reset demo" button.

## Setup

Requirements: Python 3.11+, Node 18+, MongoDB, and for payments a Stripe account in test mode plus the Stripe CLI.

```bash
cp backend/.env.example backend/.env      # fill in values
cp frontend/.env.example frontend/.env
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
uvicorn server:app --port 8001 --reload
```

```bash
cd frontend && yarn install && yarn start   # http://localhost:3000
```

Environment variables (all in `backend/.env`, none are committed; `OPERON_CLOSE_SWEEP_SECONDS` and `APP_VERSION` optional): `MONGO_URL`, `DB_NAME`, `ANTHROPIC_API_KEY`, `STRIPE_SECRET_KEY` (must be `sk_test_...`, live keys are refused), `STRIPE_WEBHOOK_SECRET`, `FRONTEND_URL`, `OPERON_SEALED_KEY` (required for bids), optional `RESEND_API_KEY` + `SENDER_EMAIL` + `OPERON_EMAIL_ALLOWLIST`, `BACKEND_PUBLIC_URL` (base of opt-out links, default `http://localhost:8001`), `OPERON_DEMO_MODE`.

### Sign-in

Demo login only: name, email, role, then a session cookie. There is no password, so anyone can sign in as any non-seed email. Do not deploy this as is.

### Stripe, test mode

Everything created in Stripe is prefixed `OPERON_`. One subscription holds three prices, created on first checkout if missing:

| Item | Name / lookup key | Price |
|---|---|---|
| Flat plan | `OPERON_Buyer_Pro` / `OPERON_buyer_pro_monthly` | $99/month |
| Meter (sum) + metered price | `OPERON_requests_posted` / `OPERON_requests_posted_usage` | $2.00 per request (assumption) |
| Meter (sum) + metered price | `OPERON_valid_quotes` / `OPERON_valid_quotes_usage` | $1.00 per valid quote (assumption) |

The two unit prices were not specified; change them with `OPERON_REQUEST_PRICE_CENTS` and `OPERON_QUOTE_PRICE_CENTS` before the first checkout (Stripe prices are immutable once created, so create a new lookup key if you change them later).

```bash
stripe listen --forward-to localhost:8001/api/billing/webhook   # prints whsec_..., put it in STRIPE_WEBHOOK_SECRET
```

Then sign in as a buyer, click "Subscribe", pay with card `4242 4242 4242 4242` (any future expiry, any CVC).

- `POST /api/billing/checkout`: Checkout Session in subscription mode with the three line items.
- `POST /api/billing/webhook`: verifies the signature on the raw body and skips event IDs already stored in `stripe_events`. On `checkout.session.completed` it marks the buyer active and creates a Stripe **credit grant** of 300 credits that applies only to the two metered prices. If the grant call fails the webhook returns 500 so Stripe retries (the grant uses an idempotency key, so a retry cannot double-grant).
- **Credits are money in Stripe.** 1 credit = `OPERON_CREDIT_VALUE_CENTS` cents, default 20 ($0.20), so 300 credits = $60 against usage. This is an assumption (it was $1, then $0.20 by decision). Credit-note and grant amounts are integer cents; the credit note for the SLA is `OPERON_REQUEST_PRICE_CENTS` = 200 = $2.00 (tested).
- **The credits shown on the dashboard come from Stripe** (credit balance summary scoped to the two prices), read live on every dashboard load. There is no local counter. If Stripe cannot be reached the dashboard says so instead of showing a number. The `credit_ledger` collection is an audit log only. The earlier customer-balance fallback was removed because it would not show up in the credit balance.

### Metering

- Posting a request sends one meter event to `OPERON_requests_posted`. Identifier: `operon_request_<contract_id>`.
- A **valid quote** sends one event to `OPERON_valid_quotes`. Identifier: `operon_quote_<bid_id>`. Valid means: submitted by a real supplier that was matched to the request, amount above 0, first quote from that supplier, request not closed. Simulated bids are never valid and never metered.
- Events are billed to the buyer's Stripe customer. Events are only sent while the buyer has an active subscription; otherwise they are recorded as `skipped_no_active_subscription` and never billed later.
- Every event is first written to the `usage_events` collection (unique identifier). A failed send is kept as `failed` and retried on the next dashboard load. Posting a request or quote never fails because Stripe is down.
- Dashboard: the two counts are the number of events accepted by Stripe (from our own ledger, not Stripe's meter summaries), plus Stripe's upcoming-invoice preview.

### 7-day quote guarantee

If a request has fewer than 3 valid quotes 7 days after it was posted, one Stripe credit note is created for the request fee. A background sweep (`OPERON_SLA_SWEEP_SECONDS`, default hourly) checks old requests. The "Demo: 7-day quote check" button on each request on the buyer dashboard runs the same check immediately (`POST /api/contracts/<id>/sla-check?demo=true`). It is idempotent: a request gets at most one credit note. The note is created against the newest paid or open invoice that can absorb it (the $99 invoice is the usual one). If no such invoice exists the result is `owed_not_issued` with the reason, and the next check retries.

### Claude

`ANTHROPIC_API_KEY` enables a two-sentence match summary and bid analysis (`ANTHROPIC_MODEL`, default `claude-sonnet-5-5`). Without it everything still works with rule-based text.

### Simulation

Bids are never created automatically. The admin-only "Simulated supplier" button on the bids page makes the next matched supplier submit a bid flagged `simulated: true`, shown as such in the UI.

### Tests

```bash
cd backend && pytest
```

Uses an in-memory Mongo (`mongomock-motor`); no database or Stripe account needed. Most Stripe calls are replaced by fakes; webhook signatures are real HMACs.

Optionally validate the exact Stripe request shapes against [stripe-mock](https://github.com/stripe/stripe-mock) (an OpenAPI-validating mock, not real Stripe):

```bash
stripe-mock -http-port 12111 &
STRIPE_MOCK_URL=http://localhost:12111 pytest
```

## Running the tests against a real MongoDB

```bash
docker run -d -p 127.0.0.1:27017:27017 mongo:7
cd backend && OPERON_TEST_MONGO_URL=mongodb://127.0.0.1:27017 pytest     # one fresh database per test, dropped afterwards
```

Without `OPERON_TEST_MONGO_URL` the suite uses an in-memory Mongo. Both modes are expected to pass.

## Live Stripe check (test mode, needs your keys)

Put `STRIPE_SECRET_KEY=sk_test_...` in `backend/.env` (never commit it). Then:

```bash
stripe listen --forward-to localhost:8001/api/billing/webhook      # prints whsec_..., put it in STRIPE_WEBHOOK_SECRET
cd backend && uvicorn server:app --port 8001
```

Sign in as a buyer, press Subscribe, pay with 4242 4242 4242 4242, then check in order: webhook delivered (`stripe listen` shows 200), credit grant exists and is scoped to the two metered prices, post a request (meter event), receive a valid quote (meter event), dashboard invoice preview shows usage and credits, award (invoice finalises), "Issue credit note" on a request with fewer than 3 valid quotes. Stripe Checkout needs the host `checkout.stripe.com` (and Stripe's JS hosts) reachable from the browser.

## Deployment checklist

Start command (`Procfile`): `cd backend && uvicorn server:app --host 0.0.0.0 --port ${PORT:-8001}`. One process: background sweeps (close, SLA) run inside it and are idempotent. Health: `GET /api/health` returns 200, or 503 if Mongo is unreachable.

Environment variables the host needs: `MONGO_URL`, `DB_NAME`, `OPERON_SEALED_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `FRONTEND_URL`, `CORS_ORIGINS`, `BACKEND_PUBLIC_URL`, `COOKIE_SECURE` (set `true` on HTTPS), `RESEND_API_KEY`, `SENDER_EMAIL`, `OPERON_EMAIL_ALLOWLIST`, `ANTHROPIC_API_KEY`. Also: `OPERON_ENV`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`. Optional: `ANTHROPIC_MODEL`, `OPERON_REQUEST_PRICE_CENTS`, `OPERON_QUOTE_PRICE_CENTS`, `OPERON_CREDIT_VALUE_CENTS`, `OPERON_CLOSE_SWEEP_SECONDS`, `OPERON_SLA_SWEEP_SECONDS`, `APP_VERSION`, `OPERON_DEMO_MODE` (leave unset in production). Frontend build-time: `REACT_APP_BACKEND_URL`. Register the Stripe webhook endpoint at `<backend>/api/billing/webhook` for `checkout.session.completed`, `customer.subscription.updated` and `customer.subscription.deleted`.

## Production mode, AI providers, email (Block H)

- **Production mode:** `OPERON_ENV=production`. No suppliers are seeded and leftover seed rows are never matched, so real suppliers must register themselves. No invented market ranges exist; the buyer price suggestion uses the request text and past **real** awards (simulated-supplier awards are excluded) and is labelled "AI estimate, not market data". Outside production the labelled "Sample data" ranges and seed suppliers still exist for demos.
- **"Simulated supplier"** is admin-only (API and button), in every mode.
- **AI:** `GEMINI_API_KEY` + `GEMINI_MODEL` (default `gemini-2.5-flash`) are used when set, else `ANTHROPIC_API_KEY`. Every prompt passes the AI firewall first (target price, sealed bids, salts and fingerprints are checked against the final text); a blocked prompt is never sent. No key, or a failed call, gives a rule-based estimate labelled "Rule-based estimate, not market data".
- **Email:** Gmail/SMTP via `SMTP_HOST`, `SMTP_PORT` (587 STARTTLS or 465 SSL), `SMTP_USER`, `SMTP_PASSWORD` (a Google app password), `SENDER_EMAIL`; else Resend; else shown on screen. Buyer approval, one email per vendor per request, **at most 5 vendors per request**, an opt-out link plus `List-Unsubscribe`, a sender-identification footer ("Sent by Operon ... on behalf of the buyer") and chain logging all stay. The buyer can **Copy invite link** for each approved vendor (the token is stored encrypted with `OPERON_SEALED_KEY`, never in clear).
- **Docker (backend only):** `docker build -t operon-backend backend`, then `docker run -p 8001:8001 --env-file backend/.env operon-backend`. It runs uvicorn as a non-root user on `$PORT` (default 8001) and has a `HEALTHCHECK` on `/api/health`.

## Stripe behaviour you will see

- **Credit notes apply to the subscription (plan) invoice.** A usage invoice that credits already covered in full has a creditable amount of $0, and Stripe rejects any credit note on it (checked live), so the $2 SLA credit goes onto the $99 plan invoice and shows up as a customer balance.
- **Usage appears within about a minute.** Meter events are aggregated asynchronously; after posting a request or a quote the invoice preview can show 0 for up to about a minute (observed: about 40 seconds).

## Built before the event vs during

Before the event (existing prototype, from the earlier Emergent-generated version): React shell and shadcn components, dashboards (buyer, supplier, admin), contracts/bids/matches API, Leaflet maps, notification preferences, Resend email hooks.

During the event (this change): removal of Emergent (auth, LLM library, tracking script, badge, build plugin); demo login; Anthropic SDK; goods/service request model with reach and coordinates; supplier offers and coordinates; haversine reach filter and scoring; 15 global USD seed suppliers; removal of random "External Supplier" generator, random "Verified" labels and hard-coded auto-bids; labelled simulation; Stripe subscription, webhook, credits and dashboard card; backend tests; env example; this README. Turn 3 additions: sealed bids with fingerprints and verify, AI firewall with prompt tests, award/contract record/in-app notices/Stripe award invoice, hash-chained event log and screen, trust card, health endpoint, Procfile, demo script.

## Known gaps

- Sealed bids and the event chain are not protected from the server operator (see above). The app server holds the encryption key and can rebuild the chain; only the anchor emails you kept would show that.
- Email has been tested against a fake Resend client, never against real Resend. DKIM/SPF, bounces and delivery are untested. `onboarding@resend.dev` can only deliver to the Resend account owner.
- Public invite and opt-out endpoints have no rate limiting or CAPTCHA.
- A bidder who is only reachable by the link has no account: they see their revealed bid by reopening the link.
- Demo login still lets anyone claim the admin role.
- Award invoice, credit notes, meters, credit grants and the live webhook have only been checked against stripe-mock request shapes, not real Stripe.
- Market ranges are made-up demo values.
- The frontend was compiled but not driven in a browser in this environment.

- Nothing has been run against real Stripe (Checkout with 4242, Stripe CLI webhook forwarding, meters, credit grants, invoice preview, credit notes). See the pull request for exactly what was and was not tested.
- Demo login has no authentication.
- No cancellation UI (the `customer.subscription.deleted` webhook does mark the buyer inactive).
- Supplier contact details are not stored (the old fake phone numbers and emails were removed).
