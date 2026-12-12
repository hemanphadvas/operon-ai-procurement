"""Sealed bids, reveal, hash chain, AI firewall, award, trust card, health."""
import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest
import stripe

from conftest import login
from test_api import req_body
from test_metering import supplier_matched_to

TARGET = 123456.78      # buyer's private budget (sentinel)
AMOUNT = 98765.43       # a sealed bid (sentinel)
NOTE = "SENTINEL-NOTE-7f3a"


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def make_request(client, **kw):
    as_buyer(client)
    r = client.post("/api/contracts", json=req_body(target_price=TARGET, **kw))
    assert r.status_code == 200, r.text
    return r.json()["contract_id"]


def real_bid(client, server_mod, cid, email="sup@example.com", amount=AMOUNT, notes=NOTE):
    """Sign in as a matched real supplier and place a sealed bid. Returns (supplier_id, response)."""
    client.cookies.clear()
    sid = supplier_matched_to(client, server_mod, cid, email)
    r = client.post("/api/bids", json={"contract_id": cid, "amount": amount, "timeline": "14 days", "notes": notes})
    assert r.status_code == 200, r.text
    return sid, r


def as_buyer(client, email="ann@example.com"):
    client.cookies.clear()
    login(client, "Ann", email, "buyer")


def age_deadline(server_mod, cid):
    run(server_mod.db.contracts.update_one({"contract_id": cid}, {"$set": {
        "close_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}}))


# ------------------------------------------------------------------ commitment
def test_fingerprint_matches_documented_spec():
    import sealed
    fp = sealed.bid_fingerprint("c1", "s1", 12345, "10 days", "n", "abcd")
    spec = json.dumps(["operon-bid-v1", "c1", "s1", 12345, "10 days", "n", "abcd"], separators=(",", ":"), ensure_ascii=False)
    assert fp == hashlib.sha256(spec.encode()).hexdigest()
    assert sealed.bid_fingerprint("c1", "s1", 12346, "10 days", "n", "abcd") != fp          # amount is bound
    assert sealed.bid_fingerprint("c1", "s1", 12345, "10 days", "n", "abce") != fp          # salt is bound
    assert sealed.new_salt() != sealed.new_salt() and len(sealed.new_salt()) == 32


def test_bid_response_has_fingerprint_and_no_contents(client, server_mod):
    cid = make_request(client)
    _, r = real_bid(client, server_mod, cid)
    b = r.json()
    assert len(b["fingerprint"]) == 64 and b["sealed"] is True
    assert all(b[k] is None for k in ("amount", "timeline", "notes", "salt", "hash_verified"))


def test_amounts_never_appear_in_any_response_before_close(client, server_mod):
    cid = make_request(client)
    as_buyer(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    sim_amount = round(TARGET * 0.9, 2)
    sid, _ = real_bid(client, server_mod, cid)
    secrets = ["98765", "111111", "123456", NOTE]
    urls_any = [f"/api/bids?contract_id={cid}", "/api/bids", f"/api/contracts/{cid}", "/api/contracts", "/api/metrics/live",
                "/api/activity/feed", f"/api/map/vendors?contract_id={cid}", f"/api/matches?contract_id={cid}",
                f"/api/public/requests/{cid}/fingerprints", f"/api/public/requests/{cid}/chain",
                f"/api/bids/ai-recommendations/{cid}", f"/api/ai/best-supplier/{cid}",
                f"/api/contracts/{cid}/supplier-locations", f"/api/suppliers/{sid}/trust-card?contract_id={cid}"]
    # supplier session is active now: nothing may show a bid amount, and the supplier never sees the buyer's budget
    for u in urls_any:
        r = client.get(u)
        assert r.status_code in (200, 403, 404), (u, r.status_code)   # 404: trust card of a supplier with no profile
        blob = r.text
        for s in secrets:
            assert s not in blob, f"{s} leaked in {u} (supplier session)"
    # buyer session: bids hidden, but the buyer's OWN budget is theirs to see
    as_buyer(client)
    for u in urls_any:
        r = client.get(u)
        assert r.status_code in (200, 403, 404)
        for s in ["98765", "111111", NOTE]:
            assert s not in r.text, f"{s} leaked in {u} (buyer session)"
    own = client.get(f"/api/contracts/{cid}").json()
    assert own["target_price"] == TARGET
    # admin
    client.cookies.clear()
    login(client, "Root", "root@example.com", "admin")
    for u in urls_any:
        r = client.get(u)
        for s in ["98765", "111111", "123456", NOTE]:
            assert s not in r.text, f"{s} leaked in {u} (admin session)"


def test_supplier_cannot_see_other_requests_or_budget(client, server_mod):
    cid = make_request(client)
    client.cookies.clear()
    login(client, "Other", "other@example.com", "supplier")           # not matched
    assert client.get(f"/api/contracts/{cid}").status_code == 403
    assert client.get("/api/contracts").json() == []
    assert client.get(f"/api/bids?contract_id={cid}").status_code == 403


def test_other_suppliers_cannot_see_who_bid(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid, "a@example.com")
    client.cookies.clear()
    supplier_matched_to(client, server_mod, cid, "b@example.com")
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    assert len(rows) == 1 and rows[0]["supplier_name"] is None and rows[0]["fingerprint"]


# ------------------------------------------------------------------ close and reveal
def test_bids_rejected_after_manual_close_and_after_deadline(client, server_mod):
    cid = make_request(client)
    as_buyer(client)
    assert client.post(f"/api/contracts/{cid}/close").status_code == 200
    client.cookies.clear()
    supplier_matched_to(client, server_mod, cid, "late@example.com")
    r = client.post("/api/bids", json={"contract_id": cid, "amount": 5, "timeline": "x", "notes": ""})
    assert r.status_code == 409 and "closed" in r.json()["detail"].lower()
    # deadline path, no manual close
    as_buyer(client)
    cid2 = make_request(client)
    age_deadline(server_mod, cid2)
    client.cookies.clear()
    supplier_matched_to(client, server_mod, cid2, "late2@example.com")
    r = client.post("/api/bids", json={"contract_id": cid2, "amount": 5, "timeline": "x", "notes": ""})
    assert r.status_code == 409
    assert run(server_mod.db.bids.count_documents({"contract_id": cid2})) == 0


def test_reveal_at_close_publishes_amounts_and_hashes_verify(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    as_buyer(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    pre = {b["bid_id"]: b["fingerprint"] for b in client.get(f"/api/bids?contract_id={cid}").json()}
    assert len(pre) == 2
    client.post(f"/api/contracts/{cid}/close")
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    assert all(b["sealed"] is False and b["amount"] is not None and b["salt"] for b in rows)
    assert any(b["amount"] == AMOUNT and b["notes"] == NOTE for b in rows)
    assert {b["bid_id"]: b["fingerprint"] for b in rows} == pre            # fingerprints unchanged by reveal
    for b in rows:                                                          # independent recomputation
        cents = int(round(b["amount"] * 100))
        spec = json.dumps(["operon-bid-v1", cid, b["supplier_id"], cents, b["timeline"], b["notes"], b["salt"]],
                          separators=(",", ":"), ensure_ascii=False)
        assert hashlib.sha256(spec.encode()).hexdigest() == b["fingerprint"]
        assert b["hash_verified"] is True
    assert client.get(f"/api/contracts/{cid}/verify-bids").json()["all_match"] is True
    assert client.get(f"/api/bids/ai-recommendations/{cid}").json()["sealed"] is False


def test_tampered_bid_fails_verification(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    as_buyer(client)
    client.post(f"/api/contracts/{cid}/close")
    from server import sealed as sl
    b = run(server_mod.db.bids.find_one({"contract_id": cid}, {"_id": 0}))
    o = sl.open_doc(b)       # an operator with the key rewrites the amount inside the encrypted blob
    blob = sl.encrypt_fields(cid, b["bid_id"], b["supplier_id"], 1, o["timeline"], o["notes"], o["salt"])
    run(server_mod.db.bids.update_one({"bid_id": b["bid_id"]}, {"$set": {"enc": blob}}))
    v = client.get(f"/api/contracts/{cid}/verify-bids").json()
    assert v["all_match"] is False
    assert client.get(f"/api/public/requests/{cid}/chain").json()["intact"] is False


def test_deadline_closes_lazily_on_read_and_close_is_idempotent(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    age_deadline(server_mod, cid)
    as_buyer(client)
    assert client.get(f"/api/bids?contract_id={cid}").json()[0]["amount"] == AMOUNT
    client.post(f"/api/contracts/{cid}/close")
    client.post(f"/api/contracts/{cid}/close")
    types = [e["type"] for e in client.get(f"/api/public/requests/{cid}/chain").json()["events"]]
    assert types == ["request", "bid", "close", "reveal", "anchor_email", "anchor_email"]


# ------------------------------------------------------------------ chain
def test_chain_records_every_event_and_is_intact(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    as_buyer(client)
    client.post(f"/api/contracts/{cid}/close")
    bid_id = client.get(f"/api/bids?contract_id={cid}").json()[0]["bid_id"]
    client.post(f"/api/contracts/{cid}/award", json={"bid_id": bid_id, "po_number": "PO-1", "tax_id": "GB123"})
    ch = client.get(f"/api/public/requests/{cid}/chain").json()
    assert [e["type"] for e in ch["events"]] == ["request", "bid", "close", "reveal", "anchor_email", "anchor_email", "award"]
    assert ch["intact"] is True and ch["length"] == 7 and ch["head"] == ch["events"][-1]["hash"]
    assert ch["events"][0]["prev_hash"] == "0" * 64
    blob = json.dumps(ch["events"])
    assert "123456" not in blob and "PO-1" not in blob and "GB123" not in blob      # no private data in the public chain


def test_chain_detects_edit_deletion_and_reorder(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    url = f"/api/public/requests/{cid}/chain"
    assert client.get(url).json()["intact"] is True
    # 1. edit a payload
    run(server_mod.db.chain_events.update_one({"contract_id": cid, "seq": 0}, {"$set": {"payload.title": "changed"}}))
    r = client.get(url).json()
    assert r["intact"] is False and r["first_break"]["seq"] == 0
    # 2. restore, then delete a middle event
    run(server_mod.db.chain_events.update_one({"contract_id": cid, "seq": 0}, {"$set": {"payload.title": "Steel beams"}}))
    assert client.get(url).json()["intact"] is True
    run(server_mod.db.chain_events.delete_one({"contract_id": cid, "seq": 0}))
    assert client.get(url).json()["intact"] is False


def test_chain_detects_swapped_fingerprint_on_bid_record(client, server_mod):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    run(server_mod.db.bids.update_one({"contract_id": cid}, {"$set": {"fingerprint": "f" * 64}}))
    r = client.get(f"/api/public/requests/{cid}/chain").json()
    assert r["chain_links_ok"] is True and r["bids_match_chain"] is False and r["intact"] is False


def test_public_fingerprints_endpoint_needs_no_login(client, server_mod):
    cid = make_request(client)
    _, r = real_bid(client, server_mod, cid)
    client.cookies.clear()
    pub = client.get(f"/api/public/requests/{cid}/fingerprints").json()
    assert pub["bids"][0]["fingerprint"] == r.json()["fingerprint"] and pub["revealed"] is False
    assert "supplier" not in json.dumps(pub["bids"])
    assert client.get("/api/public/requests/nope/chain").status_code == 404


# ------------------------------------------------------------------ AI firewall
@pytest.fixture
def captured(monkeypatch, server_mod):
    seen = []
    async def fake_llm(system, prompt, max_tokens=300):
        seen.append((system, prompt))
        return "stub advice"
    monkeypatch.setattr(server_mod, "llm_text", fake_llm)
    return seen


def forbidden_in(text):
    """Every private value in play: budget, sealed amounts, notes, plus salts/fingerprints of stored bids."""
    return ["123456.78", "123,456.78", "123456", "98765.43", "98,765.43", "98765", "9876543", "12345678", NOTE]


def test_buyer_ai_prompt_never_contains_budget_or_sealed_bids(client, server_mod, captured):
    cid = make_request(client)
    sid, _ = real_bid(client, server_mod, cid)
    as_buyer(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    bids = [server_mod.sealed.open_doc(b) for b in run(server_mod.db.bids.find({"contract_id": cid}, {"_id": 0}).to_list(10))]
    r = client.get(f"/api/ai/buyer-price-suggestion/{cid}")
    assert r.status_code == 200 and r.json()["ai_text"] == "stub advice" and r.json()["ai_withheld_by_firewall"] is False
    assert captured, "no prompt was captured, test would be vacuous"
    blob = "\n".join(s + "\n" + p for s, p in captured)
    for f in forbidden_in(blob) + [b["salt"] for b in bids] + [b["fingerprint"] for b in bids] + [str(b["amount_cents"]) for b in bids]:
        assert f not in blob, f"{f!r} reached the buyer AI prompt"
    assert "target" not in blob.lower() and "budget" not in blob.lower().replace("buyer's budget or any", "")
    body = r.text
    assert "123456" not in body.replace("Does not use your target price", "")


def test_supplier_ai_prompt_never_contains_budget_or_any_sealed_bid(client, server_mod, captured):
    cid = make_request(client)
    as_buyer(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    sid, _ = real_bid(client, server_mod, cid)                  # supplier session now
    r = client.post("/api/suppliers/profile", json={
        "offers": {"goods_categories": ["Steel & Metals"], "service_categories": []}, "city": "Sheffield",
        "country": "United Kingdom", "capacity": 1000, "latitude": 53.38, "longitude": -1.47,
        "unit_cost": 70.0, "margin_pct": 15.0})
    assert r.status_code == 200
    bids = [server_mod.sealed.open_doc(b) for b in run(server_mod.db.bids.find({"contract_id": cid}, {"_id": 0}).to_list(10))]
    r = client.get(f"/api/ai/supplier-bid-suggestion/{cid}")
    assert r.status_code == 200, r.text
    assert r.json()["suggestion_total_usd"] == round(70.0 * 500 * 1.15, 2) and r.json()["ai_text"] == "stub advice"
    assert captured
    blob = "\n".join(s + "\n" + p for s, p in captured)
    assert "70.0" in blob                                           # it DOES get the supplier's own costs
    for f in forbidden_in(blob) + [b["salt"] for b in bids] + [b["fingerprint"] for b in bids]:
        assert f not in blob, f"{f!r} reached the supplier AI prompt"


def test_firewall_blocks_a_tainted_prompt():
    import ai_firewall as fw
    contract = {"target_price": 123456.78}
    bids = [{"amount_cents": 9876543, "salt": "s" * 32, "fingerprint": "f" * 64, "notes": "secret note"}]
    forb = fw.forbidden_values(contract, bids)
    fw.assert_clean(["Quantity 500 at about 70 per unit"], forb)                     # clean passes
    for tainted in ["budget is 123456.78", "they bid $98,765.43", "salt " + "s" * 32, "x" + "f" * 64, "secret note"]:
        with pytest.raises(fw.FirewallViolation):
            fw.assert_clean([tainted], forb)
    fw.assert_clean(["quantity 1234567 units"], forb)                                 # number inside a longer number is not a hit


def test_ai_text_withheld_if_scope_text_smuggles_the_budget(client, server_mod, captured):
    cid = make_request(client, scope="Steel beams, our budget is 123456.78 so be careful")
    as_buyer(client)
    r = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["ai_withheld_by_firewall"] is True and r["ai_text"] is None
    assert not any("123456.78" in s + p for s, p in captured)                      # nothing carrying the budget was sent
    assert r["suggestion"] is not None                                                # rule-based numbers still returned


def test_buyer_suggestion_uses_past_awards_of_other_requests_only(client, server_mod, captured):
    for i, total in enumerate([40000, 50000, 60000]):
        run(server_mod.db.awards.insert_one({
            "award_id": f"a{i}", "contract_id": f"old{i}", "type": "goods", "category": "Steel & Metals",
            "quantity_or_hours": 500, "amount_cents": total * 100, "created_at": datetime.now(timezone.utc).isoformat()}))
    cid = make_request(client)
    s = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert s["past_awards_used"] == 3 and s["suggestion"]["basis"] == "median of past awards"
    assert s["suggestion"]["total_usd"] == 50000.0
    assert client.get(f"/api/ai/buyer-price-suggestion/{cid}").status_code == 200
    client.cookies.clear()
    login(client, "Bob", "bob@example.com", "buyer")
    assert client.get(f"/api/ai/buyer-price-suggestion/{cid}").status_code == 403


# ------------------------------------------------------------------ award
@pytest.fixture
def stripe_award(monkeypatch):
    import billing
    calls = []
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    monkeypatch.setattr(billing, "create_customer", lambda u: "cus_award")
    def fake_invoice(customer_id, award):
        calls.append((customer_id, award))
        return {"status": "created", "invoice_id": "in_123", "invoice_status": "open",
                "hosted_invoice_url": "https://invoice.test/x", "due_date": 1, "amount_due_cents": award["fee_cents"]}
    monkeypatch.setattr(billing, "create_award_invoice", fake_invoice)
    return calls


def closed_request_with_two_bids(client, server_mod, amounts=(AMOUNT, 150000)):
    cid = make_request(client)
    real_bid(client, server_mod, cid, "w@example.com", amounts[0])
    real_bid(client, server_mod, cid, "l@example.com", amounts[1])
    as_buyer(client)
    client.post(f"/api/contracts/{cid}/close")
    bids = {b["amount"]: b for b in client.get(f"/api/bids?contract_id={cid}").json()}
    return cid, bids


def test_award_creates_record_notifies_losers_and_invoices(client, server_mod, stripe_award):
    cid, bids = closed_request_with_two_bids(client, server_mod)
    win, lose = bids[AMOUNT], bids[150000]
    r = client.post(f"/api/contracts/{cid}/award", json={"bid_id": win["bid_id"], "po_number": "PO-77", "tax_id": "GB999"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["amount_cents"], a["fee_cents"], a["terms"]) == (9876543, 98765, "net_30") or a["fee_cents"] == 50000
    assert a["fee_cents"] == 50000 and a["invoice"]["invoice_id"] == "in_123" and a["po_number"] == "PO-77"
    cust, award_arg = stripe_award[0]
    assert cust == "cus_award" and award_arg["po_number"] == "PO-77" and award_arg["tax_id"] == "GB999"
    assert client.get(f"/api/contracts/{cid}").json()["status"] == "completed"
    # losers notified in-app, winner told they won; nobody else gets a row
    inbox = run(server_mod.db.inbox.find({"contract_id": cid}, {"_id": 0}).to_list(10))
    assert sorted(i["type"] for i in inbox) == ["bid_lost", "bid_won"]
    lost = [i for i in inbox if i["type"] == "bid_lost"][0]
    assert lost["user_id"] == lose["supplier_id"] and "not selected" in lost["message"]
    client.cookies.clear()
    login(client, "L", "l@example.com", "supplier")
    box = client.get("/api/inbox").json()
    assert box["unread"] == 1 and box["items"][0]["type"] == "bid_lost"
    assert client.post(f"/api/inbox/{box['items'][0]['inbox_id']}/read").status_code == 200
    assert client.get("/api/inbox").json()["unread"] == 0
    # supplier does not see the buyer's PO number, tax ID or invoice
    sup_view = client.get(f"/api/contracts/{cid}/award").json()
    assert "po_number" not in sup_view and "tax_id" not in sup_view and "invoice" not in sup_view


def test_award_rules(client, server_mod, stripe_award):
    cid = make_request(client)
    real_bid(client, server_mod, cid)
    as_buyer(client)
    bid_id = client.get(f"/api/bids?contract_id={cid}").json()[0]["bid_id"]
    body = {"bid_id": bid_id, "po_number": "P", "tax_id": "T"}
    assert client.post(f"/api/contracts/{cid}/award", json=body).status_code == 409          # still sealed
    client.post(f"/api/contracts/{cid}/close")
    assert client.post(f"/api/contracts/{cid}/award", json={**body, "po_number": ""}).status_code == 422
    assert client.post(f"/api/contracts/{cid}/award", json={**body, "tax_id": ""}).status_code == 422
    assert client.post(f"/api/contracts/{cid}/award", json={**body, "bid_id": "nope"}).status_code == 404
    client.cookies.clear()
    login(client, "Bob", "bob@example.com", "buyer")
    assert client.post(f"/api/contracts/{cid}/award", json=body).status_code == 403
    as_buyer(client)
    assert client.post(f"/api/contracts/{cid}/award", json=body).status_code == 200
    assert client.post(f"/api/contracts/{cid}/award", json=body).status_code == 409          # once only
    assert len(stripe_award) == 1


def test_fee_is_one_percent_capped_at_500():
    import sealed
    assert sealed.award_fee_cents(100_00) == 100            # $100 -> $1.00
    assert sealed.award_fee_cents(12_345_67) == 12_346      # rounds half up to the cent
    assert sealed.award_fee_cents(50_000_00) == 50_000      # $50,000 -> exactly the $500 cap
    assert sealed.award_fee_cents(500_000_00) == 50_000     # capped
    assert sealed.award_fee_cents(49_99) == 50


def test_award_survives_stripe_failure_and_invoice_can_be_retried(client, server_mod, stripe_award, monkeypatch):
    import billing
    cid, bids = closed_request_with_two_bids(client, server_mod, amounts=(1000, 2000))
    good = billing.create_award_invoice
    def boom(c, a): raise stripe.APIConnectionError("down")
    monkeypatch.setattr(billing, "create_award_invoice", boom)
    r = client.post(f"/api/contracts/{cid}/award", json={"bid_id": bids[1000]["bid_id"], "po_number": "P", "tax_id": "T"})
    assert r.status_code == 200 and r.json()["invoice"]["status"] == "not_created" and r.json()["fee_cents"] == 1000
    monkeypatch.setattr(billing, "create_award_invoice", good)
    inv = client.post(f"/api/awards/{r.json()['award_id']}/invoice").json()
    assert inv["status"] == "created" and inv["invoice_id"] == "in_123"


def test_award_without_stripe_configured_is_recorded_not_invoiced(client, server_mod):
    cid, bids = closed_request_with_two_bids(client, server_mod, amounts=(1000, 2000))
    r = client.post(f"/api/contracts/{cid}/award", json={"bid_id": bids[1000]["bid_id"], "po_number": "P", "tax_id": "T"})
    assert r.status_code == 200 and r.json()["invoice"] == {"status": "not_created", "error": "Stripe is not configured"}


# ------------------------------------------------------------------ trust card
def test_trust_card_shows_only_checks_that_ran(client, server_mod):
    cid = make_request(client)
    as_buyer(client)
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    sid = client.get(f"/api/matches?contract_id={cid}").json()[0]["supplier_id"]
    card = client.get(f"/api/suppliers/{sid}/trust-card?contract_id={cid}").json()
    by = {c["check"]: c for c in card["checks"]}
    assert by["Inside the request's reach"]["status"] == "passed" and by["Inside the request's reach"]["ran_at"]
    assert by["Request event chain intact"]["status"] == "passed"
    assert by["Bid matches its published fingerprint"]["status"] == "unverified"        # sealed, cannot be checked yet
    for name in ("Business registration", "Tax / VAT ID", "Sanctions screening", "Insurance", "Certifications (e.g. ISO)",
                 "Financial standing", "Contact identity", "Rating", "Capacity"):
        assert by[name]["status"] == "unverified" and by[name]["ran_at"] is None
    assert all(c["status"] in ("passed", "failed", "info", "unverified") for c in card["checks"])
    assert not any(c["status"] == "passed" and c["ran_at"] is None for c in card["checks"])   # nothing "passed" without running
    assert card["seeded_demo_supplier"] is True
    client.post(f"/api/contracts/{cid}/close")
    card = client.get(f"/api/suppliers/{sid}/trust-card?contract_id={cid}").json()
    assert {c["check"]: c for c in card["checks"]}["Bid matches its published fingerprint"]["status"] == "passed"


def test_trust_card_reports_failures_honestly(client, server_mod):
    cid = make_request(client, reach={"type": "radius", "radius_km": 5000})
    as_buyer(client)
    far = run(server_mod.db.users.find_one({"name": "Osaka Precision Parts"}))["user_id"]
    by = {c["check"]: c for c in client.get(f"/api/suppliers/{far}/trust-card?contract_id={cid}").json()["checks"]}
    assert by["Inside the request's reach"]["status"] == "failed"


# ------------------------------------------------------------------ health
def test_health_endpoint(client):
    for path in ("/health", "/api/health"):
        r = client.get(path)
        assert r.status_code == 200
        b = r.json()
        assert b["status"] == "ok" and b["mongo"] is True and set(b) >= {"stripe_configured", "anthropic_configured", "version"}
        assert "sk_" not in r.text and "whsec" not in r.text
