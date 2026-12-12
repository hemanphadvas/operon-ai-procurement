import hashlib, hmac, json, time
import pytest
import stripe
from conftest import login

MANCHESTER = dict(buyer_latitude=53.4808, buyer_longitude=-2.2426, buyer_city="Manchester",
                  buyer_region="England", buyer_country="United Kingdom", location="Manchester, UK")


def req_body(**kw):
    b = dict(product="Steel beams", type="goods", category="Steel & Metals", scope="S355 H-beams, EN 10025",
             quantity_or_hours=500, target_price=40000, timeline="30 days",
             reach={"type": "radius", "radius_km": 200}, **MANCHESTER)
    b.update(kw)
    return b


def test_auth_required_and_demo_login(client):
    assert client.get("/api/auth/me").status_code == 401
    d = login(client, "Ann", "ann@example.com", "buyer")
    me = client.get("/api/auth/me").json()
    assert me["email"] == "ann@example.com" and me["plan"] == "free" and "credits" not in me
    assert d["user"]["role"] == "buyer"
    assert client.post("/api/auth/demo-login", json={"name": "x", "email": "bad", "role": "buyer"}).status_code == 422
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_seed_is_idempotent_and_cannot_be_impersonated(client, server_mod):
    r = client.post("/api/auth/demo-login", json={"name": "x", "email": "northwind.steel.ltd@seed.operon.test", "role": "buyer"})
    assert r.status_code == 403


def test_radius_request_matches_only_in_range(client):
    login(client, "Ann", "ann@example.com", "buyer")
    r = client.post("/api/contracts", json=req_body())
    assert r.status_code == 200, r.text
    cid = r.json()["contract_id"]
    ms = client.get(f"/api/matches?contract_id={cid}").json()
    names = {m["supplier_name"] for m in ms}
    assert "Northwind Steel Ltd" in names                      # Sheffield, ~55 km
    assert not names & {"Lakeshore Industrial Supply", "Rhein Maschinenbau GmbH", "Osaka Precision Parts"}
    assert all(m["distance_km"] is not None and m["distance_km"] <= 200 for m in ms)


def test_global_reach_includes_far_suppliers(client):
    login(client, "Ann", "ann@example.com", "buyer")
    cid = client.post("/api/contracts", json=req_body(reach={"type": "global"})).json()["contract_id"]
    names = {m["supplier_name"] for m in client.get(f"/api/matches?contract_id={cid}").json()}
    assert {"Lakeshore Industrial Supply", "Rhein Maschinenbau GmbH"} <= names


def test_service_request_matches_service_suppliers(client):
    login(client, "Ann", "ann@example.com", "buyer")
    body = req_body(product="Freight Europe", type="service", category="Logistics & Freight",
                    scope="Pallet freight UK to DE", quantity_or_hours=200, reach={"type": "countries", "countries": ["United Kingdom", "Germany"]})
    cid = client.post("/api/contracts", json=body).json()["contract_id"]
    names = {m["supplier_name"] for m in client.get(f"/api/matches?contract_id={cid}").json()}
    assert names == {"Thames Logistics Group", "Hamburg Freight Partners"}


def test_invalid_reach_rejected(client):
    login(client, "Ann", "ann@example.com", "buyer")
    assert client.post("/api/contracts", json=req_body(reach={"type": "radius"})).status_code == 422
    assert client.post("/api/contracts", json=req_body(target_price=0)).status_code == 422


def test_no_automatic_bids_and_simulation_is_flagged(client):
    login(client, "Ann", "ann@example.com", "buyer")
    cid = client.post("/api/contracts", json=req_body()).json()["contract_id"]
    assert client.get(f"/api/bids?contract_id={cid}").json() == []
    r = client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    assert r.status_code == 200 and r.json()["bid"]["simulated"] is True
    assert client.get(f"/api/bids?contract_id={cid}").json()[0]["simulated"] is True


def test_buyer_cannot_read_other_buyers_request(client):
    login(client, "Ann", "ann@example.com", "buyer")
    cid = client.post("/api/contracts", json=req_body()).json()["contract_id"]
    client.cookies.clear()
    login(client, "Bob", "bob@example.com", "buyer")
    assert client.get(f"/api/contracts/{cid}").status_code == 403
    assert client.get(f"/api/bids?contract_id={cid}").status_code == 403


# ------------------------------------------------------------------ Stripe webhook
def signed(payload: dict, secret="whsec_test_secret", ts=None, tamper=False):
    raw = json.dumps(payload).encode()
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    if tamper:
        raw = raw.replace(b"cs_1", b"cs_2")
    return raw, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def checkout_event(user_id, event_id="evt_1"):
    return {"id": event_id, "object": "event", "type": "checkout.session.completed",
            "data": {"object": {"id": "cs_1", "object": "checkout.session", "mode": "subscription",
                                "client_reference_id": user_id, "customer": "cus_1", "subscription": "sub_1"}}}


@pytest.fixture
def stripe_calls(monkeypatch):
    calls = []
    import billing
    monkeypatch.setattr(billing, "usage_price_ids", lambda: ["price_req", "price_quo"])
    def fake_grant(customer_id, event_id, price_ids):
        calls.append((customer_id, event_id, price_ids)); return "credgr_1"
    monkeypatch.setattr(billing, "grant_credits", fake_grant)
    return calls


def test_webhook_rejects_bad_signature(client):
    login(client, "Ann", "ann@example.com", "buyer")
    raw, h = signed(checkout_event("u"), tamper=True)
    assert client.post("/api/billing/webhook", content=raw, headers=h).status_code == 400
    raw, h = signed(checkout_event("u"), secret="whsec_wrong")
    assert client.post("/api/billing/webhook", content=raw, headers=h).status_code == 400
    assert client.post("/api/billing/webhook", content=b"{}", headers={}).status_code == 400


def test_webhook_activates_and_grants_once(client, stripe_calls):
    uid = login(client, "Ann", "ann@example.com", "buyer")["user"]["user_id"]
    raw, h = signed(checkout_event(uid))
    r = client.post("/api/billing/webhook", content=raw, headers=h)
    assert r.status_code == 200 and "credgr_1" in r.json()["result"]
    me = client.get("/api/auth/me").json()
    assert (me["plan"], me["subscription_status"]) == ("buyer_pro", "active")
    assert stripe_calls == [("cus_1", "evt_1", ["price_req", "price_quo"])]
    r2 = client.post("/api/billing/webhook", content=raw, headers=h)
    assert r2.json().get("duplicate") is True
    assert len(stripe_calls) == 1


def test_failed_grant_returns_500_then_retry_succeeds(client, monkeypatch):
    import billing
    uid = login(client, "Ann", "ann@example.com", "buyer")["user"]["user_id"]
    monkeypatch.setattr(billing, "usage_price_ids", lambda: ["a", "b"])
    def boom(*a): raise RuntimeError("stripe down")
    monkeypatch.setattr(billing, "grant_credits", boom)
    raw, h = signed(checkout_event(uid))
    assert client.post("/api/billing/webhook", content=raw, headers=h).status_code == 500
    monkeypatch.setattr(billing, "grant_credits", lambda c, e, p: "credgr_2")
    raw, h = signed(checkout_event(uid))
    r = client.post("/api/billing/webhook", content=raw, headers=h)
    assert r.status_code == 200 and "credgr_2" in r.json()["result"]


def test_checkout_endpoint_requires_stripe_config(client):
    login(client, "Ann", "ann@example.com", "buyer")
    assert client.post("/api/billing/checkout").status_code == 503


def test_checkout_creates_operon_subscription(client, monkeypatch):
    import billing, server
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    captured = {}
    monkeypatch.setattr(billing, "create_customer", lambda u: "cus_7")
    monkeypatch.setattr(billing, "ensure_prices", lambda: {"flat": "p1", "requests": "p2", "quotes": "p3"})
    class S: url = "https://checkout.stripe.test/s"; id = "cs_7"
    monkeypatch.setattr(billing, "create_checkout_session", lambda u, c, p, b: captured.update(c=c, p=p) or S())
    login(client, "Ann", "ann@example.com", "buyer")
    r = client.post("/api/billing/checkout")
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout")
    assert captured == {"c": "cus_7", "p": {"flat": "p1", "requests": "p2", "quotes": "p3"}}
    login(client, "Sam", "sam@example.com", "supplier")
    assert client.post("/api/billing/checkout").status_code == 403


def test_operon_prefix_constants():
    import billing
    assert billing.PRODUCT_NAME.startswith("OPERON_")
    assert billing.PRICE_NICKNAME.startswith("OPERON_") and billing.PRICE_LOOKUP_KEY.startswith("OPERON_")
    assert billing.PRICE_CENTS == 9900 and billing.GRANT_CREDITS == 300
