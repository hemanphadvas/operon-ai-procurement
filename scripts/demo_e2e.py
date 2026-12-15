"""Scripted version of the README demo.

    python scripts/demo_e2e.py [BASE_URL] [--path goods|service|both]

goods   : one goods request -> sealed bids -> close -> verify -> award -> invoice -> loser notice
service : one service request (hours, service category, reach filter) -> approved outreach (if any provider has a
          contact inbox) -> sealed bids -> close -> best-and-final round -> verify -> award -> chain check

Talks to a running server through its public API only. Needs `httpx`. The server needs OPERON_SEALED_KEY set.
The invoice step needs Stripe test keys on the server; without them the invoice is reported as "not created".
Emails: with no RESEND_API_KEY on the server they are shown on screen (this script reads them from the API);
with a key, only OPERON_EMAIL_ALLOWLIST addresses receive anything.
"""
import hashlib
import json
import sys
import time

import httpx

args = [a for a in sys.argv[1:] if not a.startswith("--")]
BASE = (args[0] if args else "http://localhost:8001").rstrip("/")
PATH = "both"
if "--path" in sys.argv:
    PATH = sys.argv[sys.argv.index("--path") + 1]
stamp = int(time.time())


def session(name, role, email=None):
    c = httpx.Client(base_url=BASE + "/api", timeout=30)
    r = c.post("/auth/demo-login", json={"name": name, "email": email or f"{name.lower()}{stamp}@example.com", "role": role})
    r.raise_for_status()
    c.headers["Authorization"] = "Bearer " + r.json()["session_token"]
    return c, r.json()["user"]


def step(msg):
    print(f"\n== {msg}")


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        sys.exit(1)


def recompute(cid, b):
    canon = json.dumps(["operon-bid-v1", cid, b["supplier_id"], int(round(b["amount"] * 100)), b["timeline"], b["notes"], b["salt"]],
                       separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode()).hexdigest()


def profile(c, name, goods, services, city, lat, lon, unit_cost):
    r = c.post("/suppliers/profile", json={
        "offers": {"goods_categories": goods, "service_categories": services}, "city": city, "country": "United Kingdom",
        "latitude": lat, "longitude": lon, "capacity": 5000, "company_name": name, "unit_cost": unit_cost, "margin_pct": 15})
    check(r.status_code == 200, f"profile {name}: {r.status_code}")


MANCHESTER = {"buyer_latitude": 53.4808, "buyer_longitude": -2.2426, "buyer_city": "Manchester",
              "buyer_region": "England", "buyer_country": "United Kingdom", "location": "Manchester, UK"}

health = httpx.get(BASE + "/api/health", timeout=10).json()
check(health.get("status") == "ok", f"health: {health}")
check(health.get("sealed_key_configured") is True, "OPERON_SEALED_KEY is set on the server (bids are encrypted at rest)")
print("  email mode:", health.get("email_mode"), "| allowlist size:", health.get("email_allowlist_size"))


def finish(buyer, cid, bids_by_supplier, po):
    step("Verify: recompute every fingerprint locally")
    bids = buyer.get("/bids", params={"contract_id": cid}).json()
    for b in bids:
        check(recompute(cid, b) == b["fingerprint"], f"round {b['round']} bid {b['amount']:>10} matches its fingerprint")
    check(buyer.get(f"/contracts/{cid}/verify-bids").json()["all_match"], "server-side verify agrees")
    chain = httpx.get(f"{BASE}/api/public/requests/{cid}/chain").json()
    check(chain["intact"], f"public chain intact: {chain['length']} events, head {chain['head'][:16]}...")
    print("  event types:", ", ".join(e["type"] for e in chain["events"]))
    step("Award the lowest real bid, with PO number and tax ID")
    real = [b for b in bids if not b.get("simulated")]
    winner = min(real, key=lambda b: b["amount"])
    r = buyer.post(f"/contracts/{cid}/award", json={"bid_id": winner["bid_id"], "po_number": f"PO-{PATH}-{stamp}", "tax_id": "GB123456789"})
    check(r.status_code == 200, f"awarded {winner['amount']}: {r.status_code} {r.text[:160]}")
    award = r.json()
    print("  fee:", award["fee_cents"] / 100, "USD, terms: net 30")
    print("  invoice:", json.dumps(award.get("invoice")))
    loser = [c for sid, c in bids_by_supplier.items() if sid != winner["supplier_id"]]
    if loser:
        inbox = loser[0].get("/inbox").json()
        check(inbox["unread"] >= 1, f"loser inbox: {inbox['items'][0]['message']}")


# --------------------------------------------------------------------------- goods
def goods_path():
    step("GOODS: two real suppliers near Manchester publish profiles")
    sup1, u1 = session("DemoSupA", "supplier")
    sup2, u2 = session("DemoSupB", "supplier")
    profile(sup1, "Demo Steel A", ["Steel & Metals"], [], "Sheffield", 53.38, -1.47, 60)
    profile(sup2, "Demo Steel B", ["Steel & Metals"], [], "Sheffield", 53.38, -1.47, 70)
    step("Buyer posts a goods request (Manchester, 200 km, private target price)")
    buyer, _ = session("DemoBuyer", "buyer")
    r = buyer.post("/contracts", json={
        "product": "Steel beams", "type": "goods", "category": "Steel & Metals", "scope": "S355 H-beams, EN 10025",
        "quantity_or_hours": 500, "target_price": 40000, "timeline": "30 days", "reach": {"type": "radius", "radius_km": 200}, **MANCHESTER})
    check(r.status_code == 200, f"request created: {r.status_code}")
    cid = r.json()["contract_id"]
    check(len(buyer.get("/matches", params={"contract_id": cid}).json()) >= 2, "suppliers matched")
    step("Suppliers bid; only fingerprints are visible")
    for c, amt in ((sup1, 31500), (sup2, 33200)):
        r = c.post("/bids", json={"contract_id": cid, "amount": amt, "timeline": "21 days", "notes": "ex works"})
        check(r.status_code == 200 and r.json().get("amount") is None, f"bid {amt} accepted, response carries no amount")
    admin, _ = session("Admin", "admin")                      # 'Simulated supplier' is admin-only
    print("  simulated supplier (admin):", admin.post(f"/simulate/bid/{cid}", params={"vendor_index": 0}).status_code)
    sealed_view = buyer.get("/bids", params={"contract_id": cid}).json()
    check(all(b["sealed"] and b.get("amount") is None for b in sealed_view), "buyer sees fingerprints only")
    step("Close and reveal (demo shortcut)")
    check(buyer.post(f"/contracts/{cid}/close").status_code == 200, "closed")
    check(sup1.post("/bids", json={"contract_id": cid, "amount": 1, "timeline": "x"}).status_code == 409, "late bid rejected")
    finish(buyer, cid, {u1["user_id"]: sup1, u2["user_id"]: sup2}, "goods")


# --------------------------------------------------------------------------- service
def service_path():
    step("SERVICE: two real logistics providers (Leeds, Hull) and one goods-only supplier (Sheffield)")
    leeds, u1 = session("DemoHaulA", "supplier")
    hull, u2 = session("DemoHaulB", "supplier")
    goods, _ = session("DemoGoodsOnly", "supplier")
    profile(leeds, "Demo Haulage Leeds", [], ["Logistics & Freight"], "Leeds", 53.80, -1.55, 55)
    profile(hull, "Demo Haulage Hull", [], ["Logistics & Freight"], "Hull", 53.74, -0.33, 60)
    profile(goods, "Demo Goods Only", ["Steel & Metals"], [], "Manchester", 53.48, -2.24, 10)
    step("Buyer posts a SERVICE request: 120 hours, Logistics & Freight, radius 300 km")
    buyer, _ = session("DemoBuyer", "buyer")
    body = {"product": "Weekly pallet freight UK to EU", "type": "service", "category": "Logistics & Freight",
            "scope": "Weekly pallet collections from Manchester, customs paperwork included", "quantity_or_hours": 120,
            "target_price": 9000, "timeline": "Start in 2 weeks", "reach": {"type": "radius", "radius_km": 300}, **MANCHESTER}
    r = buyer.post("/contracts", json=body)
    check(r.status_code == 200, f"service request created: {r.status_code}")
    c = r.json()
    cid = c["contract_id"]
    check(c["type"] == "service" and c["quantity_or_hours"] == 120, "stored as service with 120 hours")
    names = sorted(m["supplier_name"] for m in buyer.get("/matches", params={"contract_id": cid}).json())
    print("  matched:", names)
    check({"DemoHaulA", "DemoHaulB"} <= set(names) or {"Demo Haulage Leeds", "Demo Haulage Hull"} <= set(names), "both haulage providers matched")
    check(not any("Goods" in n or "Pennine" in n for n in names), "goods-only suppliers are not matched to a service")
    check(not any("Hamburg" in n for n in names), "Hamburg (offers the service, ~900 km away) is outside the radius")

    step("Approved outreach: proposal first, nothing sent until approved")
    prop = buyer.get(f"/contracts/{cid}/outreach/proposal").json()
    print("  providers:", [(p["name"], p["email_masked"], p["selectable"]) for p in prop["providers"]])
    pick = [p["supplier_id"] for p in prop["providers"] if p["selectable"]]
    invite = None
    if pick:
        res = buyer.post(f"/contracts/{cid}/outreach/approve", json={"supplier_ids": pick}).json()["results"]
        print("  results:", [r["status"] for r in res])
        again = buyer.post(f"/contracts/{cid}/outreach/approve", json={"supplier_ids": pick}).json()["results"]
        check(all(r["status"] == "already_contacted" for r in again), "second approval sends nothing (no repeats)")
        shown = [r for r in res if r["status"] == "shown_on_screen"]
        if shown:
            invite = shown[0]["email"]["bid_link"].rsplit("/", 1)[1]
            print("  email shown on screen to:", shown[0]["email"]["to"])
    else:
        print("  (no provider has a contact inbox; run `OPERON_DEMO_MODE=true python demo_reset.py --yes` with OPERON_EMAIL_ALLOWLIST set to test this step)")

    step("Round 1: sealed bids")
    for c_, amt in ((leeds, 7800), (hull, 8400)):
        r = c_.post("/bids", json={"contract_id": cid, "amount": amt, "timeline": "2 weeks", "notes": "hourly rate"})
        check(r.status_code == 200 and r.json().get("amount") is None, f"bid {amt} sealed")
    if invite:
        anon = httpx.Client(base_url=BASE + "/api", timeout=30)
        info = anon.get(f"/invite/{invite}").json()
        check(info["request"]["unit"] == "hours", f"invite link works without sign-up (state {info['state']}, unit hours)")
    check(buyer.post(f"/contracts/{cid}/close").status_code == 200, "closed and revealed")

    step("Best-and-final round: identical notice to every bidder, new close time, sealed again")
    close_at = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 3600))
    r = buyer.post(f"/contracts/{cid}/round-two", json={"close_at": close_at})
    check(r.status_code == 200, f"round two opened: {r.status_code} {r.text[:120]}")
    print("  notice hash:", r.json()["notice"]["notice_hash"][:24] + "...")
    check(buyer.post(f"/contracts/{cid}/round-two", json={"close_at": close_at}).status_code == 409, "a second extra round is refused")
    for c_, amt in ((leeds, 7500), (hull, 7900)):
        r = c_.post("/bids", json={"contract_id": cid, "amount": amt, "timeline": "10 days", "notes": "best and final"})
        check(r.status_code == 200 and r.json()["round"] == 2 and r.json().get("amount") is None, f"round-2 bid {amt} sealed")
    r2 = [b for b in buyer.get("/bids", params={"contract_id": cid}).json() if b["round"] == 2]
    check(all(b["sealed"] and b["amount"] is None for b in r2), "round-2 amounts hidden from the buyer")
    check(buyer.post(f"/contracts/{cid}/close").status_code == 200, "round 2 closed and revealed")
    out = buyer.get(f"/contracts/{cid}/outreach").json()
    print("  anchor emails:", [(a["round"], a["status"]) for a in out["anchors"]])
    finish(buyer, cid, {u1["user_id"]: leeds, u2["user_id"]: hull}, "service")


if PATH in ("goods", "both"):
    goods_path()
if PATH in ("service", "both"):
    service_path()
print("\nDemo flow passed.")
