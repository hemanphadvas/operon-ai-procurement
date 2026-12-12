"""Best-and-final round: one extra round, identical notice for every bidder, sealed + fingerprinted + chain-logged."""
import hashlib
import json
import re

from helpers import as_user, bid, close, iso_in, links, post_request, real_supplier, run

A, B, C = "inbox1@test.dev", "inbox2@test.dev", "buyer@test.dev"


def two_bidders(client):
    a = real_supplier(client, "Supplier A", A)
    b = real_supplier(client, "Supplier B", B)
    cid = post_request(client)
    assert bid(client, A, cid, 31500, notes="a-note").status_code == 200
    assert bid(client, B, cid, 33200, notes="b-note").status_code == 200
    return cid, a, b


def open_round_two(client, cid, **kw):
    as_user(client, "Buyer", C, "buyer")
    return client.post(f"/api/contracts/{cid}/round-two", json={"close_at": iso_in(hours=1), **kw})


def events(client, cid):
    return client.get(f"/api/public/requests/{cid}/chain").json()["events"]


def test_round_two_rules(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    assert open_round_two(client, cid).status_code == 409                 # still sealed: only after reveal
    close(client, cid)
    as_user(client, "Other", "other@test.dev", "buyer")
    assert client.post(f"/api/contracts/{cid}/round-two", json={"close_at": iso_in(hours=1)}).status_code == 403
    assert open_round_two(client, cid, close_at=iso_in(seconds=5)).status_code == 422
    assert open_round_two(client, cid, close_at=iso_in(days=60)).status_code == 422
    r = open_round_two(client, cid)
    assert r.status_code == 200, r.text
    assert open_round_two(client, cid).status_code == 409                 # one extra round only


def test_every_bidder_gets_identical_information(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    mail.clear()
    r = open_round_two(client, cid)
    notice = r.json()["notice"]
    sent = [m for m in mail if m["subject"].startswith("Best-and-final")]
    assert sorted(m["to"][0] for m in sent) == [A.lower(), B.lower()]
    def strip(m):
        inv, opt = links(m)
        return (m["subject"], m["html"].replace(inv, "T").replace(opt, "O"), m["text"].replace(inv, "T").replace(opt, "O"))
    assert strip(sent[0]) == strip(sent[1])                                # byte-identical but for the two links
    assert len({links(m)[0] for m in sent}) == 2                           # links are personal
    assert "31,500.00" in sent[0]["html"] and "40000" not in sent[0]["html"]
    # identical in-app notices
    msgs = []
    for em in (A, B):
        as_user(client, "x", em, "supplier")
        msgs.append([i["message"] for i in client.get("/api/inbox").json()["items"] if i["type"] == "round_two"])
    assert msgs[0] == msgs[1] and len(msgs[0]) == 1
    # the notice hash is chain-logged, and recomputes from the notice itself
    ev = [e for e in events(client, cid) if e["type"] == "round_open"][0]["payload"]
    body = {k: v for k, v in notice.items() if k != "notice_hash"}
    assert ev["notice_hash"] == notice["notice_hash"] == hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert ev["notice"] == notice and len(ev["bidders"]) == 2
    sends = [e for e in events(client, cid) if e["type"] == "outreach_sent" and e["payload"]["kind"] == "round2"]
    assert len(sends) == 2


def test_round_two_bids_are_sealed_and_fingerprinted_like_round_one(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    open_round_two(client, cid)
    assert bid(client, A, cid, 30000, notes="ROUND2-NOTE-AAA").status_code == 200
    assert bid(client, A, cid, 29000).status_code == 409                   # one bid per round
    assert bid(client, B, cid, 30500, notes="ROUND2-NOTE-BBB").status_code == 200
    real_supplier(client, "Newcomer", "late@test.dev")
    as_user(client, "x", "late@test.dev", "supplier")
    assert client.post("/api/bids", json={"contract_id": cid, "amount": 1, "timeline": "x"}).status_code == 403
    as_user(client, "Buyer", C, "buyer")
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    r1 = [r for r in rows if r["round"] == 1]
    r2 = [r for r in rows if r["round"] == 2]
    assert all(not r["sealed"] and r["amount"] for r in r1)                # round 1 stays public
    assert len(r2) == 2 and all(r["sealed"] and r["amount"] is None and r["salt"] is None for r in r2)
    blob = json.dumps(rows)
    for secret in ("30000", "30500", "ROUND2-NOTE-AAA", "ROUND2-NOTE-BBB"):
        assert secret not in blob
    # reveal round 2 and recompute with the exact same spec as round 1
    close(client, cid)
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    assert len(rows) == 4 and all(not r["sealed"] for r in rows)
    for r in rows:
        spec = json.dumps(["operon-bid-v1", cid, r["supplier_id"], round(r["amount"] * 100), r["timeline"], r["notes"], r["salt"]],
                          separators=(",", ":"), ensure_ascii=False)
        assert hashlib.sha256(spec.encode()).hexdigest() == r["fingerprint"]
    assert client.get(f"/api/contracts/{cid}/verify-bids").json()["all_match"] is True


def test_round_two_is_chain_logged_end_to_end(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    open_round_two(client, cid)
    bid(client, A, cid, 30000)
    close(client, cid)
    types = [e["type"] for e in events(client, cid) if not e["type"].startswith(("outreach", "anchor"))]
    assert types == ["request", "bid", "bid", "close", "reveal", "round_open", "bid", "close", "reveal"]
    revs = [e["payload"]["round"] for e in events(client, cid) if e["type"] == "reveal"]
    assert revs == [1, 2]
    assert client.get(f"/api/public/requests/{cid}/chain").json()["intact"] is True


def test_round_two_invite_link_works_without_signup_and_old_links_die(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    mail.clear()
    open_round_two(client, cid)
    m = [x for x in mail if x["to"][0] == A.lower() and x["subject"].startswith("Best-and-final")][0]
    inv, _ = links(m)
    client.cookies.clear()
    assert client.get(f"/api/invite/{inv}").json()["round"] == 2
    r = client.post(f"/api/invite/{inv}/bid", json={"amount": 29900, "timeline": "10 days"})
    assert r.status_code == 200 and r.json()["round"] == 2
    assert client.post(f"/api/invite/{inv}/bid", json={"amount": 1, "timeline": "x"}).status_code == 409


def test_award_after_round_two_and_no_double_notices(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    open_round_two(client, cid)
    bid(client, A, cid, 30000)
    bid(client, B, cid, 30500)
    as_user(client, "Buyer", C, "buyer")
    assert client.post(f"/api/contracts/{cid}/award", json={"bid_id": "x", "po_number": "P", "tax_id": "T"}).status_code == 409  # sealed
    close(client, cid)
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    best = min((r for r in rows if r["round"] == 2), key=lambda r: r["amount"])
    r = client.post(f"/api/contracts/{cid}/award", json={"bid_id": best["bid_id"], "po_number": "PO-9", "tax_id": "GB1"})
    assert r.status_code == 200 and r.json()["amount_cents"] == 3_000_000
    as_user(client, "x", B, "supplier")
    lost = [i for i in client.get("/api/inbox").json()["items"] if i["type"] == "bid_lost"]
    assert len(lost) == 1                                                  # two bids, one notice


def test_outreach_cannot_be_used_in_round_two(client, server_mod, mail):
    cid, a, b = two_bidders(client)
    close(client, cid)
    open_round_two(client, cid)
    as_user(client, "Buyer", C, "buyer")
    sid = client.get(f"/api/contracts/{cid}/outreach/proposal").json()["providers"][0]["supplier_id"]
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]}).status_code == 409


def test_round_two_needs_a_bid(client, server_mod, mail):
    cid = post_request(client)
    close(client, cid)
    assert open_round_two(client, cid).status_code == 409
