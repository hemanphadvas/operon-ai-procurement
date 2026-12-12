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

Limit: the server stores the salt and amount until reveal, so whoever runs the database can read them. Sealing protects bidders from the buyer, other suppliers and the API, not from the operator.

**AI firewall.** `backend/ai_firewall.py` builds prompts from whitelisted fields only. The buyer price suggestion gets the public request spec, a public market range and past awards on *other* requests. The supplier bid suggestion gets the public request spec, that supplier's own cost and margin, and the public range. Before every call a runtime guard checks the prompt against the buyer's target price, all sealed amounts, salts, fingerprints and notes, and refuses to call the model on a hit. `tests/test_sealed.py` captures the prompts and fails if any of those values appear. Market ranges are demo values in `backend/seed.py`, not real market data.

**Award.** After reveal the buyer picks a winner and enters a PO number and tax ID (both required). This creates a contract record, notifies losing suppliers in their in-app inbox, and creates a Stripe invoice for the award fee: 1% of the awarded amount, capped at $500, net 30, PO number and tax ID as invoice custom fields. The invoice is finalized, not emailed. If Stripe fails the award still stands and the invoice can be retried (`POST /api/awards/{id}/invoice`). Awards to a "Simulated supplier" bid are allowed and labelled, so the demo can run end to end.

**Audit log.** Every request event (request, bid, close, reveal, award) is appended to a per-request hash chain: each hash covers the previous hash. `/chain/{contract_id}` (no login) recomputes the whole chain and shows whether it is intact, plus the head hash. It also cross-checks bid fingerprints in the chain against the stored bids. Limit: this detects edits and deletions by anyone who does not rebuild the chain. The operator could recompute it, so copy the head hash somewhere you control to catch that. There is no external anchoring.

**Trust card.** Only checks that really ran are shown, with run time: inside reach, offers the category, bid matches fingerprint (after reveal), chain intact. Awards recorded on Operon is a count, not a badge. Licences, insurance, sanctions screening, company registration and similar are listed as "unverified". Ratings are self-declared or demo values and labelled so.

## Deploy

Health: `GET /api/health` (also `/health`) returns 200 with `status`, Mongo reachability and whether Stripe/Anthropic are configured (never the keys); 503 if Mongo is unreachable.

Start command (also in `Procfile`):

```bash
cd backend && uvicorn server:app --host 0.0.0.0 --port ${PORT:-8001}
```

Set the env vars above plus `COOKIE_SECURE=true` behind HTTPS, and build the frontend with `REACT_APP_BACKEND_URL=<backend url>`. Demo login has no passwords, so do not expose this as a real service.

## Demo script (about 5 minutes)

Scripted version: `python scripts/demo_e2e.py http://localhost:8001` (checks each step and exits non-zero on failure).

1. Sign in as a supplier ("Demo Steel", offers Steel & Metals, Sheffield 53.38 / -1.47, unit cost 60, margin 15). Open a second browser profile and do the same as a second supplier.
2. Sign in as a buyer. Create a request: goods, Steel & Metals, 500 units, target price 40000, Manchester, radius 200 km, close in 1 hour. Open it: the matched suppliers appear.
3. Back as each supplier, bid (try "AI bid suggestion" first). The bid shows only a fingerprint. As the buyer, confirm the bids page shows fingerprints, no amounts.
4. As the buyer press **Simulated supplier** once, then **Close now and reveal (demo)**. Amounts appear. Press **Verify**: every row says "hash matches". A bid submitted now is rejected.
5. Pick a winner, enter a PO number and tax ID, press **Award**. The contract record shows the fee (1%, cap $500, net 30) and the Stripe invoice id (needs a Stripe test key, otherwise "not created" with a retry button). The losing supplier's inbox shows the notice.
6. Open "the tamper-evident event log": chain intact, events request, bid, close, reveal, award.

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

Environment variables (all in `backend/.env`, none are committed; `OPERON_CLOSE_SWEEP_SECONDS` and `APP_VERSION` optional): `MONGO_URL`, `DB_NAME`, `ANTHROPIC_API_KEY`, `STRIPE_SECRET_KEY` (must be `sk_test_...`, live keys are refused), `STRIPE_WEBHOOK_SECRET`, `FRONTEND_URL`, optional `RESEND_API_KEY`.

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
- **Credits are money in Stripe.** 1 credit = `OPERON_CREDIT_VALUE_CENTS` cents, default 100 ($1), so 300 credits = $300 against usage. This is an assumption; it changed from the first version of this README (1 cent), because $3 would not cover a single month of usage at the prices above.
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

Bids are never created automatically. The "Simulated supplier" button on the bids page makes the next matched supplier submit a bid flagged `simulated: true`, shown as such in the UI.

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

## Built before the event vs during

Before the event (existing prototype, from the earlier Emergent-generated version): React shell and shadcn components, dashboards (buyer, supplier, admin), contracts/bids/matches API, Leaflet maps, notification preferences, Resend email hooks.

During the event (this change): removal of Emergent (auth, LLM library, tracking script, badge, build plugin); demo login; Anthropic SDK; goods/service request model with reach and coordinates; supplier offers and coordinates; haversine reach filter and scoring; 15 global USD seed suppliers; removal of random "External Supplier" generator, random "Verified" labels and hard-coded auto-bids; labelled simulation; Stripe subscription, webhook, credits and dashboard card; backend tests; env example; this README. Turn 3 additions: sealed bids with fingerprints and verify, AI firewall with prompt tests, award/contract record/in-app notices/Stripe award invoice, hash-chained event log and screen, trust card, health endpoint, Procfile, demo script.

## Known gaps

- Sealed bids and the event chain are not protected from the server operator (see above). Operon holds salts and can rebuild the chain.
- Award invoice, credit notes, meters, credit grants and the live webhook have only been checked against stripe-mock request shapes, not real Stripe.
- Market ranges are made-up demo values.
- The frontend was compiled but not driven in a browser in this environment.

- Nothing has been run against real Stripe (Checkout with 4242, Stripe CLI webhook forwarding, meters, credit grants, invoice preview, credit notes). See the pull request for exactly what was and was not tested.
- Demo login has no authentication.
- No cancellation UI (the `customer.subscription.deleted` webhook does mark the buyer inactive).
- Supplier contact details are not stored (the old fake phone numbers and emails were removed).
