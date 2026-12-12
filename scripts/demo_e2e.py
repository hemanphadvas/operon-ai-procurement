"""Scripted version of the README demo: one goods request, sealed bids, verify, award, invoice.

    python scripts/demo_e2e.py [http://localhost:8001]

Needs `httpx` (already in backend/requirements.txt). Talks to a running server only through its public API.
The invoice step needs Stripe test keys on the server and an active subscription is NOT required for
the award; without Stripe configured the script reports the invoice as "not created" and still passes.
"""
import hashlib
import json
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8001").rstrip("/")
stamp = int(time.time())


def session(name, role):
    c = httpx.Client(base_url=BASE + "/api", timeout=30)
    r = c.post("/auth/demo-login", json={"name": name, "email": f"{name.lower()}{stamp}@example.com", "role": role})
    r.raise_for_status()
    c.headers["Authorization"] = "Bearer " + r.json()["session_token"]
    return c, r.json()["user"]


def step(msg):
    print(f"\n== {msg}")


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        sys.exit(1)


health = httpx.get(BASE + "/api/health", timeout=10).json()
check(health.get("status") == "ok", f"health: {health}")

step("Two real suppliers near Manchester sign in and publish profiles")
sup1, u1 = session("DemoSupA", "supplier")
sup2, u2 = session("DemoSupB", "supplier")
for c, nm, cost in ((sup1, "Demo Steel A", 60), (sup2, "Demo Steel B", 70)):
    r = c.post("/suppliers/profile", json={
        "offers": {"goods_categories": ["Steel & Metals"], "service_categories": []},
        "city": "Sheffield", "country": "United Kingdom", "latitude": 53.38, "longitude": -1.47,
        "capacity": 5000, "company_name": nm, "unit_cost": cost, "margin_pct": 15})
    check(r.status_code == 200, f"profile {nm}: {r.status_code}")

step("Buyer posts a goods request (Manchester, 200 km radius, private target price)")
buyer, bu = session("DemoBuyer", "buyer")
r = buyer.post("/contracts", json={
    "product": "Steel beams", "type": "goods", "category": "Steel & Metals", "scope": "S355 H-beams, EN 10025",
    "quantity_or_hours": 500, "target_price": 40000, "timeline": "30 days", "location": "Manchester, UK",
    "reach": {"type": "radius", "radius_km": 200}, "buyer_latitude": 53.4808, "buyer_longitude": -2.2426,
    "buyer_city": "Manchester", "buyer_region": "England", "buyer_country": "United Kingdom"})
check(r.status_code == 200, f"request created: {r.status_code} {r.text[:120]}")
cid = r.json()["contract_id"]
matches = buyer.get("/matches", params={"contract_id": cid}).json()
check(len(matches) >= 2, f"{len(matches)} suppliers matched")

step("Suppliers bid; only fingerprints are visible")
bodies = {u1["user_id"]: (sup1, 31500, "21 days", "ex works"), u2["user_id"]: (sup2, 33200, "14 days", "delivered")}
for uid, (c, amt, tl, notes) in bodies.items():
    r = c.post("/bids", json={"contract_id": cid, "amount": amt, "timeline": tl, "notes": notes})
    check(r.status_code == 200, f"bid {amt} accepted")
    check("amount" not in r.text or r.json().get("amount") is None, "bid response carries no amount")
sim = buyer.post(f"/simulate/bid/{cid}", params={"vendor_index": 0})
print("  simulated supplier bid:", sim.status_code)
sealed_view = buyer.get("/bids", params={"contract_id": cid}).json()
check(all(b["sealed"] and b.get("amount") is None for b in sealed_view), "buyer sees fingerprints only")
for b in sealed_view:
    print("   ", b["fingerprint"])
fp_before = {b["bid_id"]: b["fingerprint"] for b in sealed_view}

step("Close and reveal (demo shortcut for waiting until close_at)")
check(buyer.post(f"/contracts/{cid}/close").status_code == 200, "closed")
late = sup1.post("/bids", json={"contract_id": cid, "amount": 1, "timeline": "x", "notes": ""})
check(late.status_code == 409, f"late bid rejected ({late.status_code})")

step("Verify: recompute every fingerprint locally")
bids = buyer.get("/bids", params={"contract_id": cid}).json()
for b in bids:
    cents = int(round(b["amount"] * 100))
    canon = json.dumps(["operon-bid-v1", cid, b["supplier_id"], cents, b["timeline"], b["notes"], b["salt"]],
                       separators=(",", ":"), ensure_ascii=False)
    ok = hashlib.sha256(canon.encode()).hexdigest() == fp_before[b["bid_id"]]
    check(ok, f"bid {b['amount']:>10} matches the fingerprint published before close")
check(buyer.get(f"/contracts/{cid}/verify-bids").json()["all_match"], "server-side verify agrees")
chain = httpx.get(f"{BASE}/api/public/requests/{cid}/chain").json()
check(chain["intact"], f"public chain intact, {chain['length']} events, head {chain['head'][:16]}...")

step("Award the lowest real bid, with PO number and tax ID")
winner = min((b for b in bids if not b.get("simulated")), key=lambda b: b["amount"])
r = buyer.post(f"/contracts/{cid}/award", json={"bid_id": winner["bid_id"], "po_number": "PO-DEMO-001", "tax_id": "GB123456789"})
check(r.status_code == 200, f"awarded: {r.status_code} {r.text[:200]}")
award = r.json()
print("  fee:", award["fee_cents"] / 100, "USD  terms: net 30")
print("  invoice:", json.dumps(award.get("invoice"), indent=2))

step("Losers are notified in-app")
loser = sup2 if winner["supplier_id"] == u1["user_id"] else sup1
inbox = loser.get("/inbox").json()
check(inbox["unread"] >= 1, f"loser inbox: {inbox['items'][0]['message']}")
print("\nDemo flow passed.")
