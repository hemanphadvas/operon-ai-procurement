# Operon: B2B procurement matching

Buyers post a request for goods or a service. Operon filters suppliers by the buyer's reach, then ranks the survivors by category fit, capacity and rating. Suppliers bid, the buyer picks one. Buyers can subscribe ($99/month plus usage, Stripe test mode) and receive a 300-credit Stripe credit grant.

Stack: React (frontend), FastAPI (backend), MongoDB, Anthropic Python SDK, Stripe.

## How matching works

1. **Reach filter first.** `radius` uses haversine distance between buyer and supplier coordinates. `city`, `region`, `country`, `countries` compare supplier fields. `global` passes everyone.
2. **Category must hit.** A goods request only looks at the supplier's `offers.goods_categories`, a service request only at `offers.service_categories`.
3. **Score (0-100):** category up to 50, capacity up to 20 (supplier capacity vs `quantity_or_hours`), rating up to 30. Code: `backend/matching.py`.

Request fields: `type` (goods or service), `scope` (specs or scope of work), `quantity_or_hours`, `target_price` (USD, set by buyer), `reach`, buyer coordinates (`buyer_latitude`, `buyer_longitude`). Supplier fields: `offers`, `city`, `region`, `country`, `latitude`, `longitude`, `capacity`, `rating`.

Seed data: 15 suppliers (UK, US, Germany, France, Netherlands, China, Singapore, Japan, South Korea), goods and services, inserted at startup. Ratings and capacities are made-up demo values.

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

Environment variables (all in `backend/.env`, none are committed): `MONGO_URL`, `DB_NAME`, `ANTHROPIC_API_KEY`, `STRIPE_SECRET_KEY` (must be `sk_test_...`, live keys are refused), `STRIPE_WEBHOOK_SECRET`, `FRONTEND_URL`, optional `RESEND_API_KEY`.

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

During the event (this change): removal of Emergent (auth, LLM library, tracking script, badge, build plugin); demo login; Anthropic SDK; goods/service request model with reach and coordinates; supplier offers and coordinates; haversine reach filter and scoring; 15 global USD seed suppliers; removal of random "External Supplier" generator, random "Verified" labels and hard-coded auto-bids; labelled simulation; Stripe subscription, webhook, credits and dashboard card; backend tests; env example; this README.

## Known gaps

- Nothing has been run against real Stripe (Checkout with 4242, Stripe CLI webhook forwarding, meters, credit grants, invoice preview, credit notes). See the pull request for exactly what was and was not tested.
- Demo login has no authentication.
- No cancellation UI (the `customer.subscription.deleted` webhook does mark the buyer inactive).
- Supplier contact details are not stored (the old fake phone numbers and emails were removed).
