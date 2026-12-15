"""Reset to a clean demo state: two buyers, the seed suppliers, no old requests.

Destructive. It only runs when OPERON_DEMO_MODE=true, from the CLI (`python demo_reset.py --yes`)
or from the admin-only button (POST /api/admin/demo-reset).

Deleted: requests, bids, matches, awards, chain events, outreach/opt-outs/anchors, inbox, activity, usage rows,
credit notes, every non-seed non-admin user (and their sessions/profiles).
Kept: seed suppliers, admin users, Stripe webhook idempotency records (so old events cannot replay).
Not touched: anything inside Stripe (customers, subscriptions, invoices created earlier stay there).
Opt-outs are cleared too, which is only acceptable because this is demo data.
"""
import uuid
from datetime import datetime, timezone
from typing import Iterable

import mailer
from seed import seed_suppliers

WIPE = ["contracts", "bids", "matches", "awards", "chain_events", "outreach", "outreach_approvals", "optouts",
        "anchors", "inbox", "activity_feed", "vendor_invitations", "usage_events", "credit_notes"]
DEFAULT_BUYERS = ["demo.buyer1@example.com", "demo.buyer2@example.com"]


async def reset_demo(db, keep_user_ids: Iterable[str] = ()) -> dict:
    keep = set(keep_user_ids)
    deleted = {}
    for name in WIPE:
        deleted[name] = (await db[name].delete_many({})).deleted_count
    doomed = [u["user_id"] async for u in db.users.find({"role": {"$ne": "admin"}, "seeded": {"$ne": True}}, {"_id": 0, "user_id": 1})
              if u["user_id"] not in keep]
    if doomed:
        await db.user_sessions.delete_many({"user_id": {"$in": doomed}})
        await db.supplier_profiles.delete_many({"user_id": {"$in": doomed}})
        await db.notification_preferences.delete_many({"user_id": {"$in": doomed}})
        await db.theme_preferences.delete_many({"user_id": {"$in": doomed}})
        await db.users.delete_many({"user_id": {"$in": doomed}})
    deleted["users"] = len(doomed)
    seeded = await seed_suppliers(db)

    inboxes = sorted(mailer.allowlist())
    seeds = await db.supplier_profiles.find({"seeded": True}, {"_id": 0, "user_id": 1, "company_name": 1}).sort("company_name", 1).to_list(100)
    for i, sp in enumerate(seeds):
        if inboxes:   # demo contact = one of YOUR allowlisted inboxes, never a real provider address
            await db.supplier_profiles.update_one({"user_id": sp["user_id"]}, {"$set": {
                "contact_email": inboxes[i % len(inboxes)], "contact_is_demo_inbox": True}})
        else:
            await db.supplier_profiles.update_one({"user_id": sp["user_id"]}, {"$unset": {"contact_email": "", "contact_is_demo_inbox": ""}})

    emails = (inboxes[:2] + DEFAULT_BUYERS)[:2] if len(inboxes) >= 2 else DEFAULT_BUYERS
    buyers = []
    for n, email in enumerate(emails, 1):
        existing = await db.users.find_one({"email": email}, {"_id": 0})
        if existing:                       # an admin owns this address; leave it alone
            continue
        uid = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one({"user_id": uid, "email": email, "name": f"Demo Buyer {n}", "picture": None,
                                   "role": "buyer", "company_name": f"Demo Buyer {n} Ltd", "plan": "free",
                                   "subscription_status": "none", "created_at": datetime.now(timezone.utc).isoformat()})
        buyers.append({"user_id": uid, "email": email, "name": f"Demo Buyer {n}"})
    return {"deleted": deleted, "seed_suppliers_inserted": seeded, "seed_suppliers": len(seeds),
            "seed_contacts_mapped_to_allowlist": len(inboxes) > 0, "buyers": buyers,
            "note": "Stripe objects created earlier were not touched."}
