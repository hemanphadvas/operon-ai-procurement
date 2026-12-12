"""Metering, Stripe-sourced credits, invoice preview and the 7-day / 3-quote credit note.
Stripe network calls are replaced by an in-memory fake; see test_stripe_mock.py for schema validation."""
from datetime import datetime, timedelta, timezone
import pytest
import stripe
from conftest import login
from test_api import req_body, signed, checkout_event


class FakeStripe:
    def __init__(self):
        self.events, self.notes, self.fail_events = [], [], False

    def send(self, event_name, customer_id, identifier, value=1):
        if self.fail_events:
            raise stripe.APIConnectionError("net down")
        self.events.append((event_name, customer_id, identifier, value))

    def note(self, customer_id, subscription_id, contract_id, cents):
        self.notes.append((customer_id, subscription_id, contract_id, cents)); return f"cn_{len(self.notes)}"


@pytest.fixture
def fake(monkeypatch):
    import billing
    f = FakeStripe()
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    monkeypatch.setattr(billing, "send_meter_event", f.send)
    monkeypatch.setattr(billing, "create_credit_note", f.note)
    monkeypatch.setattr(billing, "usage_price_ids", lambda: ["price_req", "price_quo"])
    monkeypatch.setattr(billing, "grant_credits", lambda c, e, p: "credgr_1")
    # never let a test fall through to the real Stripe API
    monkeypatch.setattr(billing, "credit_balance", lambda c, p: {"available_cents": 30000, "ledger_cents": 30000,
                                                                 "available_credits": 300.0, "source": "stripe"})
    monkeypatch.setattr(billing, "invoice_preview", lambda c, s: {"total_cents": 9900, "lines": [], "currency": "usd"})
    return f


def subscribed_buyer(client, email="ann@example.com"):
    uid = login(client, "Ann", email, "buyer")["user"]["user_id"]
    raw, h = signed(checkout_event(uid, "evt_" + uid))
    assert client.post("/api/billing/webhook", content=raw, headers=h).status_code == 200
    return uid


def supplier_matched_to(client, server_mod, cid, email="sup@example.com"):
    """A real (non-seed) supplier who is matched to the request, signed in on this client."""
    import asyncio
    d = login(client, "Sup", email, "supplier")["user"]
    loop = asyncio.new_event_loop()
    loop.run_until_complete(server_mod.db.matches.insert_one({
        "match_id": "m_" + d["user_id"], "contract_id": cid, "supplier_id": d["user_id"],
        "supplier_name": "Sup", "score": 50, "status": "pending", "ai_recommendation": "x",
        "created_at": datetime.now(timezone.utc).isoformat()}))
    return d["user_id"]


def post_request(client):
    r = client.post("/api/contracts", json=req_body())
    assert r.status_code == 200, r.text
    return r.json()["contract_id"]


def test_one_meter_event_per_request_with_unique_identifier(client, fake):
    subscribed_buyer(client)
    c1, c2 = post_request(client), post_request(client)
    names = [e[0] for e in fake.events]
    ids = [e[2] for e in fake.events]
    assert names == ["OPERON_requests_posted"] * 2
    assert ids == [f"operon_request_{c1}", f"operon_request_{c2}"] and len(set(ids)) == 2
    assert all(e[1] == "cus_1" and e[3] == 1 for e in fake.events)


def test_meter_is_idempotent(client, server_mod, fake):
    import asyncio, billing
    uid = subscribed_buyer(client)
    cid = post_request(client)
    loop = asyncio.new_event_loop()
    assert loop.run_until_complete(billing.meter(server_mod.db, "request", uid, cid)) == "duplicate"
    assert len(fake.events) == 1


def test_no_meter_event_without_active_subscription(client, fake):
    login(client, "Ann", "free@example.com", "buyer")
    post_request(client)
    assert fake.events == []
    s = client.get("/api/billing/summary").json()
    assert s["usage"]["requests_posted"] == 0 and s["usage"]["not_billed"] == 1


def test_valid_quote_meters_once_and_invalid_do_not(client, server_mod, fake):
    subscribed_buyer(client)
    cid = post_request(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")             # simulated: never metered
    assert [e[0] for e in fake.events] == ["OPERON_requests_posted"]
    buyer_cookies = dict(client.cookies)
    sup = supplier_matched_to(client, server_mod, cid)
    body = {"contract_id": cid, "amount": 100, "timeline": "10 days", "notes": "n"}
    assert client.post("/api/bids", json={**body, "amount": 0}).status_code == 422
    r = client.post("/api/bids", json=body)
    assert r.status_code == 200 and r.json()["valid"] is True
    assert client.post("/api/bids", json=body).status_code == 409       # second quote, same supplier
    quote_events = [e for e in fake.events if e[0] == "OPERON_valid_quotes"]
    assert len(quote_events) == 1 and quote_events[0][2] == f"operon_quote_{r.json()['bid_id']}"
    assert quote_events[0][1] == "cus_1"                                 # billed to the buyer, not the supplier


def test_unmatched_supplier_cannot_quote(client, fake):
    login(client, "Ann", "ann@example.com", "buyer")
    cid = post_request(client)
    client.cookies.clear()
    login(client, "Sup", "sup@example.com", "supplier")
    r = client.post("/api/bids", json={"contract_id": cid, "amount": 10, "timeline": "1d", "notes": ""})
    assert r.status_code == 403


def test_failed_meter_event_is_retried_not_lost(client, fake):
    subscribed_buyer(client)
    fake.fail_events = True
    cid = post_request(client)                          # still created
    assert fake.events == []
    fake.fail_events = False
    s = client.get("/api/billing/summary").json()        # summary retries failed sends
    assert [e[2] for e in fake.events] == [f"operon_request_{cid}"]
    assert s["usage"]["requests_posted"] == 1 and s["usage"]["failed_to_send"] == 0


def test_summary_reads_credits_and_preview_from_stripe(client, fake, monkeypatch):
    import billing
    subscribed_buyer(client)
    monkeypatch.setattr(billing, "credit_balance", lambda c, p: {"available_cents": 29800, "ledger_cents": 29800,
                                                                 "available_credits": 298.0, "source": "stripe"})
    monkeypatch.setattr(billing, "invoice_preview", lambda c, s: {"total_cents": 9900, "lines": [], "currency": "usd"})
    s = client.get("/api/billing/summary").json()
    assert s["credits"]["available_credits"] == 298.0 and s["credits"]["source"] == "stripe"
    assert s["invoice_preview"]["total_cents"] == 9900
    # a failing Stripe read must not be papered over with a local number
    def boom(*a): raise stripe.APIConnectionError("down")
    monkeypatch.setattr(billing, "credit_balance", boom)
    s = client.get("/api/billing/summary").json()
    assert s["credits"] is None and "down" in s["credits_error"]
    assert s["invoice_preview"]["total_cents"] == 9900


def _age(server_mod, cid, days):
    import asyncio
    loop = asyncio.new_event_loop()
    loop.run_until_complete(server_mod.db.contracts.update_one(
        {"contract_id": cid}, {"$set": {"created_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}}))


def test_sla_window_open_then_credit_note_after_7_days(client, server_mod, fake):
    subscribed_buyer(client)
    cid = post_request(client)
    assert client.post(f"/api/contracts/{cid}/sla-check").json()["status"] == "window_open"
    assert fake.notes == []
    _age(server_mod, cid, 8)
    r = client.post(f"/api/contracts/{cid}/sla-check").json()
    assert r["status"] == "issued" and r["valid_quotes"] == 0 and r["credit_note_id"] == "cn_1"
    assert fake.notes == [("cus_1", "sub_1", cid, 200)]
    again = client.post(f"/api/contracts/{cid}/sla-check").json()       # never a second note
    assert again["status"] == "issued" and len(fake.notes) == 1


def test_demo_button_forces_credit_note_immediately(client, fake):
    subscribed_buyer(client)
    cid = post_request(client)
    r = client.post(f"/api/contracts/{cid}/sla-check?demo=true").json()
    assert r["status"] == "issued" and r["forced"] is True and len(fake.notes) == 1


def test_three_valid_quotes_means_no_credit_note(client, server_mod, fake):
    import asyncio
    subscribed_buyer(client)
    cid = post_request(client)
    loop = asyncio.new_event_loop()
    for i in range(3):
        loop.run_until_complete(server_mod.db.bids.insert_one({
            "bid_id": f"b{i}", "contract_id": cid, "supplier_id": f"s{i}", "valid": True,
            "created_at": datetime.now(timezone.utc).isoformat()}))
    r = client.post(f"/api/contracts/{cid}/sla-check?demo=true").json()
    assert r["status"] == "met" and r["valid_quotes"] == 3 and fake.notes == []


def test_two_valid_quotes_is_not_enough_and_simulated_do_not_count(client, server_mod, fake):
    import asyncio
    subscribed_buyer(client)
    cid = post_request(client)
    loop = asyncio.new_event_loop()
    now = datetime.now(timezone.utc).isoformat()
    for i, valid in enumerate([True, True, False, False]):
        loop.run_until_complete(server_mod.db.bids.insert_one({
            "bid_id": f"b{i}", "contract_id": cid, "supplier_id": f"s{i}", "valid": valid, "created_at": now}))
    r = client.post(f"/api/contracts/{cid}/sla-check?demo=true").json()
    assert r["status"] == "issued" and r["valid_quotes"] == 2


def test_credit_note_failure_is_reported_and_retryable(client, server_mod, fake, monkeypatch):
    import billing
    subscribed_buyer(client)
    cid = post_request(client)
    def boom(*a): raise RuntimeError("no finalized invoice yet")
    monkeypatch.setattr(billing, "create_credit_note", boom)
    r = client.post(f"/api/contracts/{cid}/sla-check?demo=true").json()
    assert r["status"] == "owed_not_issued" and "invoice" in r["error"]
    monkeypatch.setattr(billing, "create_credit_note", fake.note)
    assert client.post(f"/api/contracts/{cid}/sla-check?demo=true").json()["status"] == "issued"


def test_sweep_only_touches_requests_older_than_7_days(client, server_mod, fake):
    import asyncio, billing
    subscribed_buyer(client)
    old, new = post_request(client), post_request(client)
    _age(server_mod, old, 9)
    loop = asyncio.new_event_loop()
    assert loop.run_until_complete(billing.sweep_sla(server_mod.db)) == 1
    assert [n[2] for n in fake.notes] == [old]
    assert loop.run_until_complete(billing.sweep_sla(server_mod.db)) == 0   # already settled


def test_other_buyer_cannot_trigger_sla_check(client, fake):
    subscribed_buyer(client)
    cid = post_request(client)
    client.cookies.clear()
    login(client, "Bob", "bob@example.com", "buyer")
    assert client.post(f"/api/contracts/{cid}/sla-check?demo=true").status_code == 403
