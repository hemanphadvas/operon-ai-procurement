"""Outside anchor emails at close, and encryption of sealed fields at rest."""
import json

import pytest

from helpers import as_user, bid, close, links, post_request, real_supplier, run
from helpers import set_contact

A, B, C = "inbox1@test.dev", "inbox2@test.dev", "buyer@test.dev"
KEY = "ab" * 32


def setup(client):
    real_supplier(client, "Supplier A", A)
    real_supplier(client, "Supplier B", B)
    cid = post_request(client)
    bid(client, A, cid, 98765.43, notes="SECRET-NOTE-A", timeline="TIMELINE-A")
    bid(client, B, cid, 77777.77, notes="SECRET-NOTE-B")
    return cid


def anchors(mail):
    return [m for m in mail if m["subject"].startswith(("Receipt", "Chain anchor"))]


# ------------------------------------------------------------------ encryption at rest
def dump_db(server_mod):
    out = {}
    for name in run(server_mod.db.list_collection_names()):
        out[name] = run(server_mod.db[name].find({}, {"_id": 0}).to_list(10000))
    return json.dumps(out, default=str)


def test_sealed_fields_are_not_in_the_database_before_reveal(client, server_mod, mail):
    cid = setup(client)
    doc = run(server_mod.db.bids.find_one({"contract_id": cid}, {"_id": 0}))
    assert "enc" in doc and not ({"amount_cents", "salt", "notes", "timeline", "amount"} & set(doc))
    everything = dump_db(server_mod)
    for secret in ("98765", "9876543", "SECRET-NOTE-A", "SECRET-NOTE-B", "TIMELINE-A", "77777"):
        assert secret not in everything
    assert KEY not in everything                                          # the key lives only in the environment


def test_no_key_means_no_bids_and_health_says_so(client, server_mod, mail, monkeypatch):
    real_supplier(client, "Supplier A", A)
    cid = post_request(client)
    monkeypatch.delenv("OPERON_SEALED_KEY")
    r = bid(client, A, cid, 100)
    assert r.status_code == 503 and "key" in r.json()["detail"].lower()
    assert run(server_mod.db.bids.count_documents({})) == 0
    assert client.get("/api/health").json()["sealed_key_configured"] is False
    monkeypatch.setenv("OPERON_SEALED_KEY", "not-a-key")
    assert bid(client, A, cid, 100).status_code == 503
    monkeypatch.setenv("OPERON_SEALED_KEY", KEY)
    assert bid(client, A, cid, 100).status_code == 200
    assert client.get("/api/health").json()["sealed_key_configured"] is True


def test_ciphertext_is_bound_to_its_bid(client, server_mod, mail):
    cid = setup(client)
    d1, d2 = run(server_mod.db.bids.find({"contract_id": cid}, {"_id": 0}).to_list(5))
    swapped = {**d1, "enc": d2["enc"]}
    with pytest.raises(Exception):
        server_mod.sealed.open_doc(swapped)                               # AAD mismatch: cannot move a blob to another bid
    flipped = {**d1, "enc": d1["enc"][:-4] + ("AAAA" if not d1["enc"].endswith("AAAA") else "BBBB")}
    with pytest.raises(Exception):
        server_mod.sealed.open_doc(flipped)
    assert server_mod.sealed.open_doc(d1)["amount_cents"] == 9876543


def test_wrong_key_cannot_read(client, server_mod, mail, monkeypatch):
    cid = setup(client)
    d1 = run(server_mod.db.bids.find_one({"contract_id": cid}, {"_id": 0}))
    monkeypatch.setenv("OPERON_SEALED_KEY", "cd" * 32)
    with pytest.raises(Exception):
        server_mod.sealed.open_doc(d1)


def test_reveal_still_works_and_verifies_after_encryption(client, server_mod, mail):
    cid = setup(client)
    close(client, cid)
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    assert sorted(r["amount"] for r in rows) == [77777.77, 98765.43]
    assert client.get(f"/api/contracts/{cid}/verify-bids").json()["all_match"] is True
    assert client.get(f"/api/public/requests/{cid}/chain").json()["intact"] is True


# ------------------------------------------------------------------ anchors
def test_close_emails_head_hash_and_receipts_to_buyer_and_every_bidder(client, server_mod, mail):
    cid = setup(client)
    mail.clear()
    close(client, cid)
    got = anchors(mail)
    assert sorted(m["to"][0].lower() for m in got) == sorted([A, B, C])
    ch = client.get(f"/api/public/requests/{cid}/chain").json()
    reveal = [e for e in ch["events"] if e["type"] == "reveal"][0]
    fps = {b["fingerprint"] for b in run(server_mod.db.bids.find({"contract_id": cid}, {"_id": 0}).to_list(5))}
    assert len(fps) == 2
    for m in got:
        assert reveal["hash"] in m["text"] and f"#{reveal['seq']}" in m["text"]    # head hash at close, with its event number
        to = m["to"][0].lower()
        mentioned = {f for f in fps if f in m["text"]}
        if to == C:
            assert mentioned == fps                                       # buyer: head + all receipts
        else:
            assert len(mentioned) == 1                                    # bidder: head + ONLY own receipt
        assert "98765" not in m["text"] and "SECRET-NOTE" not in m["text"]
    a_mail = [m for m in got if m["to"][0].lower() == A][0]
    a_id = run(server_mod.db.users.find_one({"email": A}, {"_id": 0}))["user_id"]
    a_fp = run(server_mod.db.bids.find_one({"supplier_id": a_id}, {"_id": 0}))["fingerprint"]
    assert a_fp in a_mail["text"]
    # the anchor in the chain is still there later, unchanged
    assert ch["events"][reveal["seq"]]["hash"] == reveal["hash"]
    assert [e["type"] for e in ch["events"]].count("anchor_email") == 3


def test_anchor_emails_are_sent_once(client, server_mod, mail):
    cid = setup(client)
    close(client, cid)
    n = len(anchors(mail))
    close(client, cid)
    as_user(client, "Buyer", C, "buyer")
    client.get(f"/api/bids?contract_id={cid}")
    assert len(anchors(mail)) == n == 3
    client.post(f"/api/contracts/{cid}/anchors/retry")
    assert len(anchors(mail)) == 3


def test_anchor_respects_allowlist_optout_and_missing_key(client, server_mod, mail, monkeypatch):
    cid = setup(client)
    run(server_mod.db.users.update_one({"email": B}, {"$set": {"email": "outsider@elsewhere.com"}}))
    close(client, cid)
    assert sorted(m["to"][0].lower() for m in anchors(mail)) == sorted([A, C])      # outsider blocked, never sent
    st = client.get(f"/api/contracts/{cid}/outreach").json()["anchors"]
    assert sorted(a["status"] for a in st) == ["blocked_not_allowlisted", "sent", "sent"]


def test_anchor_shown_on_screen_without_email_key(client, server_mod, mail, monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY")
    cid = setup(client)
    close(client, cid)
    assert mail == []
    st = client.get(f"/api/contracts/{cid}/outreach").json()["anchors"]
    assert len(st) == 3 and all(a["status"] == "shown_on_screen" and "Chain head hash" in a["screen_email"]["text"] for a in st)


def test_anchor_skips_opted_out_bidder_and_simulated_bids(client, server_mod, mail):
    real_supplier(client, "Supplier A", A)
    set_contact(server_mod, "Northwind Steel Ltd", "inbox2@test.dev")
    cid = post_request(client)
    bid(client, A, cid, 1000)
    as_user(client, "Buyer", C, "buyer")
    client.post(f"/api/simulate/bid/{cid}?vendor_index=0")
    import mailer
    run(server_mod.db.optouts.insert_one({"email_hash": mailer.email_hash(A)}))
    mail.clear()
    close(client, cid)
    assert [m["to"][0].lower() for m in anchors(mail)] == [C]
