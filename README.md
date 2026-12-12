# Operon: B2B procurement matching

Buyers post a request for goods or a service. Operon filters suppliers by the buyer's reach, then ranks the survivors by category fit, capacity and rating. Suppliers bid, the buyer picks one. Buyers can subscribe ($99/month, Stripe test mode) and receive 300 credits.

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

Everything created in Stripe is prefixed `OPERON_` (product `OPERON_Buyer_Pro`, price lookup key `OPERON_buyer_pro_monthly`). The product and price are created on first checkout if missing.

```bash
stripe listen --forward-to localhost:8001/api/billing/webhook   # prints whsec_..., put it in STRIPE_WEBHOOK_SECRET
```

Then sign in as a buyer, click "Subscribe", pay with card `4242 4242 4242 4242` (any future expiry, any CVC).

- `POST /api/billing/checkout`: creates a Checkout Session (subscription, $99/month).
- `POST /api/billing/webhook`: verifies the signature on the raw body, skips event IDs already stored in `stripe_events`. On `checkout.session.completed` it marks the buyer active and grants 300 credits. Credits are stored in the `credit_ledger` collection (unique per event ID, so replays cannot grant twice) and mirrored to Stripe as a billing credit grant, falling back to a customer credit balance if the grant call fails.
- Assumption to confirm: Stripe credits are money, so 1 app credit is mirrored as 1 cent (`OPERON_CREDIT_VALUE_CENTS`). Credit grants also only apply to metered prices, so against this flat-rate price the fallback is the one that has an effect.
- The app does not spend credits anywhere yet. They are only granted and displayed.

### Claude

`ANTHROPIC_API_KEY` enables a two-sentence match summary and bid analysis (`ANTHROPIC_MODEL`, default `claude-sonnet-5-5`). Without it everything still works with rule-based text.

### Simulation

Bids are never created automatically. The "Simulated supplier" button on the bids page makes the next matched supplier submit a bid flagged `simulated: true`, shown as such in the UI.

### Tests

```bash
cd backend && pytest
```

Uses an in-memory Mongo (`mongomock-motor`); no database or Stripe account needed. Stripe calls are stubbed, webhook signatures are real HMACs.

## Built before the event vs during

Before the event (existing prototype, from the earlier Emergent-generated version): React shell and shadcn components, dashboards (buyer, supplier, admin), contracts/bids/matches API, Leaflet maps, notification preferences, Resend email hooks.

During the event (this change): removal of Emergent (auth, LLM library, tracking script, badge, build plugin); demo login; Anthropic SDK; goods/service request model with reach and coordinates; supplier offers and coordinates; haversine reach filter and scoring; 15 global USD seed suppliers; removal of random "External Supplier" generator, random "Verified" labels and hard-coded auto-bids; labelled simulation; Stripe subscription, webhook, credits and dashboard card; backend tests; env example; this README.

## Known gaps

- The Stripe end-to-end flow (Checkout with 4242, Stripe CLI webhook forwarding) has not been run against Stripe; see the test report in the pull request.
- Demo login has no authentication.
- No spending of credits, no cancellation UI (the `customer.subscription.deleted` webhook does mark the buyer inactive).
- Supplier contact details are not stored (the old fake phone numbers and emails were removed).
