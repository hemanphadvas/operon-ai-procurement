"""Stripe (test mode) billing.

Plan: $99/month flat price + two metered prices (one per billing meter, sum aggregation),
all on one subscription. Everything created in Stripe is prefixed OPERON_.
"""
import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import stripe
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

# Flat plan
PRODUCT_NAME = "OPERON_Buyer_Pro"
PRICE_LOOKUP_KEY = "OPERON_buyer_pro_monthly"
PRICE_NICKNAME = "OPERON_Buyer_Pro_Monthly"
PRICE_CENTS = 9900

# Meters. event_name doubles as the meter's identity.
METER_REQUESTS = "OPERON_requests_posted"
METER_QUOTES = "OPERON_valid_quotes"
METERS = {
    METER_REQUESTS: dict(product="OPERON_Requests_Posted", lookup="OPERON_requests_posted_usage",
                         nickname="OPERON_Requests_Posted_Usage"),
    METER_QUOTES: dict(product="OPERON_Valid_Quotes", lookup="OPERON_valid_quotes_usage",
                       nickname="OPERON_Valid_Quotes_Usage"),
}
# Unit prices are NOT specified by the spec; these are assumptions, overridable by env.
REQUEST_PRICE_CENTS = int(os.environ.get("OPERON_REQUEST_PRICE_CENTS", "200"))
QUOTE_PRICE_CENTS = int(os.environ.get("OPERON_QUOTE_PRICE_CENTS", "100"))
UNIT_CENTS = {METER_REQUESTS: REQUEST_PRICE_CENTS, METER_QUOTES: QUOTE_PRICE_CENTS}

GRANT_CREDITS = 300
# Stripe credits are money. 1 credit = this many cents (default 20, i.e. $0.20).
CREDIT_VALUE_CENTS = int(os.environ.get("OPERON_CREDIT_VALUE_CENTS", "20"))

SLA_DAYS = 7
SLA_MIN_VALID_QUOTES = 3


def configure() -> None:
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if key and not key.startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("STRIPE_SECRET_KEY must be a test-mode key (sk_test_...)")
    stripe.api_key = key or None
    # Behind a TLS-inspecting proxy the SDK's bundled CA list is rejected; honour an explicit bundle.
    ca = os.environ.get("STRIPE_CA_BUNDLE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if ca and os.path.exists(ca):
        stripe.ca_bundle_path = ca
    base = os.environ.get("STRIPE_API_BASE")  # only for pointing at stripe-mock locally
    if base:
        stripe.api_base = base


# ------------------------------------------------------------------ catalog (sync, run in threads)
def ensure_product(name: str) -> str:
    for p in stripe.Product.list(active=True, limit=100).auto_paging_iter():
        if p.name == name:
            return p.id
    return stripe.Product.create(name=name).id


def ensure_flat_price() -> str:
    existing = stripe.Price.list(lookup_keys=[PRICE_LOOKUP_KEY], active=True, limit=1)
    if existing.data:
        return existing.data[0].id
    return stripe.Price.create(
        product=ensure_product(PRODUCT_NAME), unit_amount=PRICE_CENTS, currency="usd",
        recurring={"interval": "month"}, nickname=PRICE_NICKNAME, lookup_key=PRICE_LOOKUP_KEY).id


def ensure_meter(event_name: str) -> str:
    for m in stripe.billing.Meter.list(status="active", limit=100).auto_paging_iter():
        if m.event_name == event_name:
            return m.id
    return stripe.billing.Meter.create(
        display_name=event_name, event_name=event_name,
        default_aggregation={"formula": "sum"},
        customer_mapping={"event_payload_key": "stripe_customer_id", "type": "by_id"},
        value_settings={"event_payload_key": "value"}).id


def ensure_metered_price(event_name: str) -> str:
    cfg = METERS[event_name]
    existing = stripe.Price.list(lookup_keys=[cfg["lookup"]], active=True, limit=1)
    if existing.data:
        return existing.data[0].id
    meter_id = ensure_meter(event_name)
    return stripe.Price.create(
        product=ensure_product(cfg["product"]), currency="usd", unit_amount=UNIT_CENTS[event_name],
        billing_scheme="per_unit", nickname=cfg["nickname"], lookup_key=cfg["lookup"],
        recurring={"interval": "month", "usage_type": "metered", "meter": meter_id}).id


def ensure_prices() -> dict:
    """Find or create the flat price and both metered prices. Returns {'flat','requests','quotes'}."""
    return {"flat": ensure_flat_price(),
            "requests": ensure_metered_price(METER_REQUESTS),
            "quotes": ensure_metered_price(METER_QUOTES)}


def usage_price_ids() -> list:
    lookups = [METERS[METER_REQUESTS]["lookup"], METERS[METER_QUOTES]["lookup"]]
    found = stripe.Price.list(lookup_keys=lookups, active=True, limit=10).data
    ids = [p.id for p in found]
    if len(ids) != 2:
        raise RuntimeError("OPERON metered prices not found; has anyone started a checkout yet?")
    return ids


def create_customer(user: dict) -> str:
    return stripe.Customer.create(email=user["email"], name=user["name"],
                                  metadata={"operon_user_id": user["user_id"]}).id


def create_checkout_session(user: dict, customer_id: str, prices: dict, base_url: str):
    return stripe.checkout.Session.create(
        mode="subscription", customer=customer_id, client_reference_id=user["user_id"],
        line_items=[{"price": prices["flat"], "quantity": 1},
                    {"price": prices["requests"]},   # metered prices take no quantity
                    {"price": prices["quotes"]}],
        metadata={"operon_user_id": user["user_id"]},
        subscription_data={"metadata": {"operon_user_id": user["user_id"]}},
        success_url=f"{base_url}/buyer?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base_url}/buyer?checkout=cancelled")


# ------------------------------------------------------------------ credits (sync)
def grant_credits(customer_id: str, event_id: str, price_ids: list) -> str:
    """Stripe credit grant that applies only to the two OPERON metered prices."""
    g = stripe.billing.CreditGrant.create(
        customer=customer_id, name=f"OPERON_welcome_{GRANT_CREDITS}_credits", category="promotional",
        amount={"type": "monetary", "monetary": {"currency": "usd", "value": GRANT_CREDITS * CREDIT_VALUE_CENTS}},
        applicability_config={"scope": {"prices": [{"id": p} for p in price_ids]}},
        metadata={"operon_event_id": event_id},
        idempotency_key=f"operon_cg_{event_id}")
    return g.id


def credit_balance(customer_id: str, price_ids: list) -> dict:
    """Remaining credit, read from Stripe (never from a local counter)."""
    s = stripe.billing.CreditBalanceSummary.retrieve(
        customer=customer_id,
        filter={"type": "applicability_scope",
                "applicability_scope": {"prices": [{"id": p} for p in price_ids]}}).to_dict()
    avail = ledger = 0
    for b in s.get("balances") or []:
        avail += ((b.get("available_balance") or {}).get("monetary") or {}).get("value", 0)
        ledger += ((b.get("ledger_balance") or {}).get("monetary") or {}).get("value", 0)
    return {"available_cents": avail, "ledger_cents": ledger,
            "available_credits": avail / CREDIT_VALUE_CENTS, "source": "stripe"}


def invoice_preview(customer_id: str, subscription_id: str) -> dict:
    inv = stripe.Invoice.create_preview(customer=customer_id, subscription=subscription_id).to_dict()
    lines = [{"description": l.get("description"), "amount_cents": l.get("amount")}
             for l in ((inv.get("lines") or {}).get("data") or [])]
    return {"currency": inv.get("currency"), "subtotal_cents": inv.get("subtotal"),
            "total_cents": inv.get("total"), "amount_due_cents": inv.get("amount_due"),
            "starting_balance_cents": inv.get("starting_balance"),
            "period_end": inv.get("period_end"), "lines": lines}


# ------------------------------------------------------------------ meter events
def send_meter_event(event_name: str, customer_id: str, identifier: str, value: int = 1):
    return stripe.billing.MeterEvent.create(
        event_name=event_name, identifier=identifier,
        payload={"stripe_customer_id": customer_id, "value": str(value)})


async def meter(db, kind: str, buyer_id: str, ref_id: str) -> str:
    """Send exactly one meter event for ('request'|'quote', ref_id). The identifier is
    deterministic, so retries and replays are deduplicated by us and by Stripe."""
    event_name = METER_REQUESTS if kind == "request" else METER_QUOTES
    identifier = f"operon_{kind}_{ref_id}"
    try:
        await db.usage_events.insert_one({
            "identifier": identifier, "kind": kind, "event_name": event_name, "buyer_id": buyer_id,
            "ref_id": ref_id, "status": "pending", "created_at": datetime.now(timezone.utc).isoformat()})
    except DuplicateKeyError:
        return "duplicate"
    buyer = await db.users.find_one({"user_id": buyer_id}, {"_id": 0}) or {}
    if not (stripe.api_key and buyer.get("stripe_customer_id") and buyer.get("subscription_status") == "active"):
        await db.usage_events.update_one({"identifier": identifier}, {"$set": {"status": "skipped_no_active_subscription"}})
        return "skipped"
    return await _deliver(db, identifier, event_name, buyer["stripe_customer_id"])


async def _deliver(db, identifier: str, event_name: str, customer_id: str) -> str:
    try:
        await asyncio.to_thread(send_meter_event, event_name, customer_id, identifier)
    except Exception as e:
        logger.error("Meter event %s failed: %s", identifier, e)
        await db.usage_events.update_one({"identifier": identifier}, {"$set": {"status": "failed", "error": str(e)[:300]}})
        return "failed"
    await db.usage_events.update_one({"identifier": identifier}, {"$set": {"status": "sent"}})
    return "sent"


async def retry_failed(db, buyer_id: str) -> int:
    buyer = await db.users.find_one({"user_id": buyer_id}, {"_id": 0}) or {}
    if not buyer.get("stripe_customer_id"):
        return 0
    n = 0
    async for row in db.usage_events.find({"buyer_id": buyer_id, "status": "failed"}, {"_id": 0}):
        if await _deliver(db, row["identifier"], row["event_name"], buyer["stripe_customer_id"]) == "sent":
            n += 1
    return n


async def usage_counts(db, buyer_id: str) -> dict:
    out = {"requests_posted": 0, "valid_quotes": 0, "failed_to_send": 0, "not_billed": 0}
    async for r in db.usage_events.find({"buyer_id": buyer_id}, {"_id": 0}):
        if r["status"] == "sent":
            out["requests_posted" if r["kind"] == "request" else "valid_quotes"] += 1
        elif r["status"] == "failed":
            out["failed_to_send"] += 1
        else:
            out["not_billed"] += 1
    return out


# ------------------------------------------------------------------ award fee invoice
def create_award_invoice(customer_id: str, award: dict) -> dict:
    """Net-30 invoice for the award fee, with PO number and tax ID as custom fields. Finalized, not auto-sent."""
    aid = award["award_id"]
    inv = stripe.Invoice.create(
        customer=customer_id, collection_method="send_invoice", days_until_due=30, auto_advance=False,
        pending_invoice_items_behavior="exclude", currency="usd",
        description=f"OPERON award fee for request {award['contract_id']}",
        custom_fields=[{"name": "PO number", "value": award["po_number"][:140]},
                       {"name": "Tax ID", "value": award["tax_id"][:140]},
                       {"name": "Payment terms", "value": "Net 30"}],
        metadata={"operon_award_id": aid, "operon_contract_id": award["contract_id"]},
        idempotency_key=f"operon_inv_{aid}")
    stripe.InvoiceItem.create(
        customer=customer_id, invoice=inv.id, amount=award["fee_cents"], currency="usd",
        description=f"OPERON_award_fee: 1% of ${award['amount_cents'] / 100:,.2f}, capped at $500",
        metadata={"operon_award_id": aid}, idempotency_key=f"operon_invitem_{aid}")
    fin = stripe.Invoice.finalize_invoice(inv.id, auto_advance=False)
    return {"status": "created", "invoice_id": fin.id, "invoice_status": fin.status,
            "hosted_invoice_url": getattr(fin, "hosted_invoice_url", None), "due_date": getattr(fin, "due_date", None),
            "amount_due_cents": getattr(fin, "amount_due", None)}


# ------------------------------------------------------------------ SLA credit note
def create_credit_note(customer_id: str, subscription_id: str, contract_id: str, cents: int) -> str:
    """Credit the request posting fee against the newest paid/open invoice that can absorb it.
    Verified against live Stripe: an invoice whose usage was fully covered by the credit grant has a
    creditable amount of $0 and Stripe rejects any credit note on it, so those are skipped and the
    credit lands on the $99 plan invoice (customer balance) instead."""
    invoices = stripe.Invoice.list(customer=customer_id, subscription=subscription_id, limit=10).data
    candidates = [i for i in invoices if i.status in ("paid", "open") and (i.total or 0) >= cents]
    if not candidates:
        raise RuntimeError("no finalized invoice yet to credit (usage invoices are issued at period end)")
    last_err = None
    for inv in candidates:
        try:
            return stripe.CreditNote.create(
                invoice=inv.id, reason="product_unsatisfactory", credit_amount=cents,
                lines=[{"type": "custom_line_item",
                        "description": f"OPERON SLA credit: fewer than {SLA_MIN_VALID_QUOTES} valid quotes in {SLA_DAYS} days ({contract_id})",
                        "unit_amount": cents, "quantity": 1}],
                memo=f"OPERON SLA credit for request {contract_id}",
                metadata={"operon_contract_id": contract_id},
                idempotency_key=f"operon_cn_{contract_id}_{inv.id}").id
        except stripe.StripeError as e:
            last_err = e
    raise last_err


async def check_sla(db, contract: dict, force: bool = False) -> dict:
    """Fewer than 3 valid quotes within 7 days of posting => one credit note. Idempotent per request.
    force=True skips the wait (demo button)."""
    cid = contract["contract_id"]
    prior = await db.credit_notes.find_one({"contract_id": cid}, {"_id": 0})
    if prior and prior["status"] in ("issued", "met"):
        return prior
    created = datetime.fromisoformat(contract["created_at"])
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    deadline = created + timedelta(days=SLA_DAYS)
    if not force and datetime.now(timezone.utc) < deadline:
        return {"contract_id": cid, "status": "window_open", "deadline": deadline.isoformat()}
    valid = 0
    async for b in db.bids.find({"contract_id": cid, "valid": True}, {"_id": 0}):
        if datetime.fromisoformat(b["created_at"]).replace(tzinfo=timezone.utc) <= deadline:
            valid += 1
    base = {"contract_id": cid, "valid_quotes": valid, "forced": force,
            "checked_at": datetime.now(timezone.utc).isoformat()}
    if valid >= SLA_MIN_VALID_QUOTES:
        doc = {**base, "status": "met"}
        await db.credit_notes.update_one({"contract_id": cid}, {"$set": doc}, upsert=True)
        return doc
    buyer = await db.users.find_one({"user_id": contract["buyer_id"]}, {"_id": 0}) or {}
    try:
        if not (stripe.api_key and buyer.get("stripe_customer_id") and buyer.get("stripe_subscription_id")):
            raise RuntimeError("buyer has no Stripe subscription")
        note_id = await asyncio.to_thread(create_credit_note, buyer["stripe_customer_id"],
                                          buyer["stripe_subscription_id"], cid, REQUEST_PRICE_CENTS)
        doc = {**base, "status": "issued", "credit_note_id": note_id, "amount_cents": REQUEST_PRICE_CENTS}
    except Exception as e:
        logger.error("Credit note for %s failed: %s", cid, e)
        doc = {**base, "status": "owed_not_issued", "error": str(e)[:300], "amount_cents": REQUEST_PRICE_CENTS}
    await db.credit_notes.update_one({"contract_id": cid}, {"$set": doc}, upsert=True)
    return doc


async def sweep_sla(db) -> int:
    """Background pass: every request older than 7 days with no final SLA outcome."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SLA_DAYS)).isoformat()
    done = {r["contract_id"] async for r in db.credit_notes.find({"status": {"$in": ["issued", "met"]}}, {"_id": 0})}
    n = 0
    async for c in db.contracts.find({"created_at": {"$lte": cutoff}}, {"_id": 0}):
        if c["contract_id"] in done:
            continue
        await check_sla(db, c)
        n += 1
    return n


# ------------------------------------------------------------------ webhook
async def handle_event(db, event) -> str:
    """Process one verified event. Idempotent per event id. Returns a short status."""
    if hasattr(event, "to_dict"):  # stripe objects are not plain dicts
        event = event.to_dict()
    etype = event["type"]
    obj = event["data"]["object"]
    now = datetime.now(timezone.utc).isoformat()

    if etype == "checkout.session.completed":
        if obj.get("mode") != "subscription":
            return "ignored: not subscription"
        user_id = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("operon_user_id")
        user = await db.users.find_one({"user_id": user_id}, {"_id": 0}) if user_id else None
        if not user:
            return "ignored: unknown user"
        customer_id = obj.get("customer")
        await db.users.update_one({"user_id": user_id}, {"$set": {
            "plan": "buyer_pro", "subscription_status": "active",
            "stripe_customer_id": customer_id, "stripe_subscription_id": obj.get("subscription"),
            "activated_at": now}})
        # Audit row only. The balance shown to users always comes from Stripe.
        try:
            await db.credit_ledger.insert_one({"user_id": user_id, "event_id": event["id"], "delta": GRANT_CREDITS,
                                               "reason": "subscription_start", "status": "pending", "created_at": now})
        except DuplicateKeyError:
            row = await db.credit_ledger.find_one({"event_id": event["id"]}, {"_id": 0})
            if row and row.get("status") == "granted":
                return "active (credits already granted)"
        # Raises on failure so the webhook returns 500 and Stripe retries; the idempotency key prevents a double grant.
        price_ids = await asyncio.to_thread(usage_price_ids)
        grant_id = await asyncio.to_thread(grant_credits, customer_id, event["id"], price_ids)
        await db.credit_ledger.update_one({"event_id": event["id"]}, {"$set": {"status": "granted", "stripe_credit_grant": grant_id}})
        return f"active, credit grant {grant_id} ({GRANT_CREDITS} credits)"

    if etype in ("customer.subscription.deleted", "customer.subscription.updated"):
        status = obj.get("status")
        if etype.endswith("deleted") or status in ("canceled", "unpaid", "past_due", "incomplete_expired"):
            await db.users.update_one({"stripe_subscription_id": obj.get("id")},
                                      {"$set": {"subscription_status": "inactive", "plan": "free"}})
            return "inactive"
        return "no change"

    return "ignored"
