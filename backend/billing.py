"""Stripe (test mode) billing: OPERON_ product/price, checkout, webhook, credits."""
import os
import logging
from datetime import datetime, timezone

import stripe

logger = logging.getLogger(__name__)

PRODUCT_NAME = "OPERON_Buyer_Pro"
PRICE_LOOKUP_KEY = "OPERON_buyer_pro_monthly"
PRICE_NICKNAME = "OPERON_Buyer_Pro_Monthly"
PRICE_CENTS = 9900
GRANT_CREDITS = 300
# Stripe credits are money. Mirror 1 app credit = this many cents (override with env).
CREDIT_VALUE_CENTS = int(os.environ.get("OPERON_CREDIT_VALUE_CENTS", "1"))


def configure() -> None:
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if key and not key.startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("STRIPE_SECRET_KEY must be a test-mode key (sk_test_...)")
    stripe.api_key = key or None


def ensure_price() -> str:
    """Find or create the OPERON_ product + monthly price. Returns price id."""
    existing = stripe.Price.list(lookup_keys=[PRICE_LOOKUP_KEY], active=True, limit=1)
    if existing.data:
        return existing.data[0].id
    product = None
    for p in stripe.Product.list(active=True, limit=100).auto_paging_iter():
        if p.name == PRODUCT_NAME:
            product = p
            break
    if product is None:
        product = stripe.Product.create(name=PRODUCT_NAME, description="OPERON buyer subscription")
    price = stripe.Price.create(
        product=product.id, unit_amount=PRICE_CENTS, currency="usd",
        recurring={"interval": "month"}, nickname=PRICE_NICKNAME, lookup_key=PRICE_LOOKUP_KEY,
    )
    return price.id


def create_checkout_session(user: dict, customer_id: str, price_id: str, base_url: str):
    return stripe.checkout.Session.create(
        mode="subscription",
        customer=customer_id,
        client_reference_id=user["user_id"],
        line_items=[{"price": price_id, "quantity": 1}],
        metadata={"operon_user_id": user["user_id"]},
        subscription_data={"metadata": {"operon_user_id": user["user_id"]}},
        success_url=f"{base_url}/buyer?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base_url}/buyer?checkout=cancelled",
    )


def create_customer(user: dict) -> str:
    c = stripe.Customer.create(email=user["email"], name=user["name"],
                               metadata={"operon_user_id": user["user_id"]})
    return c.id


def grant_stripe_credits(customer_id: str, event_id: str) -> str:
    """Mirror the grant in Stripe. Try a billing credit grant, fall back to customer balance.
    Returns 'credit_grant' or 'customer_balance'. Raises if both fail."""
    cents = GRANT_CREDITS * CREDIT_VALUE_CENTS
    try:
        stripe.billing.CreditGrant.create(
            customer=customer_id,
            name=f"OPERON_welcome_{GRANT_CREDITS}_credits",
            category="promotional",
            amount={"type": "monetary", "monetary": {"currency": "usd", "value": cents}},
            applicability_config={"scope": {"price_type": "metered"}},
            metadata={"operon_event_id": event_id},
            idempotency_key=f"operon_cg_{event_id}",
        )
        return "credit_grant"
    except stripe.StripeError as e:
        logger.warning("Credit grant failed (%s); falling back to customer balance", e)
    stripe.Customer.create_balance_transaction(
        customer_id, amount=-cents, currency="usd",
        description=f"OPERON_welcome_{GRANT_CREDITS}_credits",
        metadata={"operon_event_id": event_id},
        idempotency_key=f"operon_cb_{event_id}",
    )
    return "customer_balance"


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
            "activated_at": now,
        }})
        # Ledger row first (unique on event_id) so a replay can never grant twice.
        try:
            await db.credit_ledger.insert_one({
                "user_id": user_id, "event_id": event["id"], "delta": GRANT_CREDITS,
                "reason": "subscription_start", "stripe_mirror": "pending", "created_at": now,
            })
        except Exception:
            return "active (credits already granted)"
        await db.users.update_one({"user_id": user_id}, {"$inc": {"credits": GRANT_CREDITS}})
        try:
            mirror = grant_stripe_credits(customer_id, event["id"])
        except Exception as e:
            mirror = f"failed: {e}"
            logger.error("Stripe credit mirror failed: %s", e)
        await db.credit_ledger.update_one({"event_id": event["id"]}, {"$set": {"stripe_mirror": mirror}})
        return f"active, +{GRANT_CREDITS} credits (stripe: {mirror})"

    if etype in ("customer.subscription.deleted", "customer.subscription.updated"):
        status = obj.get("status")
        if etype.endswith("deleted") or status in ("canceled", "unpaid", "past_due", "incomplete_expired"):
            await db.users.update_one({"stripe_subscription_id": obj.get("id")},
                                      {"$set": {"subscription_status": "inactive", "plan": "free"}})
            return "inactive"
        return "no change"

    return "ignored"
