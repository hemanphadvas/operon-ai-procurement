"""Approved outreach: proposal, approval, one email per provider, opt-out, allowlist, one-time bid links."""
import json

from helpers import (as_user, bid, close, iso_in, links, post_request, real_supplier, run, set_contact)


def chain_types(client, cid):
    return [e["type"] for e in client.get(f"/api/public/requests/{cid}/chain").json()["events"]]


def proposal(client, cid):
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    return client.get(f"/api/contracts/{cid}/outreach/proposal").json()


def setup(client, server_mod):
    """Northwind (seed, Sheffield) gets an allowlisted demo inbox; request in Manchester, 200 km."""
    set_contact(server_mod, "Northwind Steel Ltd", "inbox1@test.dev")
    cid = post_request(client)
    return cid


def northwind_id(client, cid):
    p = proposal(client, cid)
    return [r for r in p["providers"] if r["name"].startswith("Northwind")][0]["supplier_id"]


def test_proposal_sends_nothing_and_lists_matched_providers(client, server_mod, mail):
    cid = setup(client, server_mod)
    p = proposal(client, cid)
    assert mail == []                                   # reading the proposal never sends
    nw = [r for r in p["providers"] if r["name"].startswith("Northwind")][0]
    assert nw["has_email"] and nw["email_masked"] == "i***@test.dev" and nw["selectable"] is True
    assert p["mode"] == "resend" and "approve" in p["note"].lower()
    assert "outreach_sent" not in chain_types(client, cid)


def test_only_buyer_and_only_listed_providers(client, server_mod, mail):
    cid = setup(client, server_mod)
    as_user(client, "Other", "other@test.dev", "buyer")
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ["x"]}).status_code == 403
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ["not_matched"]}).status_code == 422
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": []}).status_code == 422
    assert mail == []


def test_approve_sends_one_email_with_links_and_no_budget(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["results"]] == ["sent"]
    assert len(mail) == 1 and mail[0]["to"] == ["inbox1@test.dev"]
    inv, opt = links(mail[0])
    assert inv and opt and "List-Unsubscribe" in mail[0]["headers"]
    assert "40000" not in mail[0]["html"] + mail[0]["text"]          # buyer's private target price
    assert "sealed" in mail[0]["html"].lower()


def test_no_repeats_for_same_provider_and_request(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    r2 = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid, sid]})
    assert r2.json()["results"][0]["status"] == "already_contacted"
    assert len(mail) == 1
    assert chain_types(client, cid).count("outreach_sent") == 1


def test_provider_without_email_is_not_contacted(client, server_mod, mail):
    cid = post_request(client)                           # Northwind has no contact email here
    sid = northwind_id(client, cid)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    assert r.json()["results"][0]["status"] == "no_email_on_file" and mail == []


def test_allowlist_blocks_everything_else(client, server_mod, mail):
    set_contact(server_mod, "Northwind Steel Ltd", "stranger@elsewhere.com")
    cid = post_request(client)
    sid = northwind_id(client, cid)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    assert r.json()["results"][0]["status"] == "blocked_not_allowlisted"
    assert mail == []                                    # never reached the provider
    types = chain_types(client, cid)
    assert "outreach_sent" not in types and "outreach_skipped" in types


def test_empty_allowlist_does_not_restrict(client, server_mod, mail, monkeypatch):
    """The allowlist is enforced only when it is set."""
    monkeypatch.setenv("OPERON_EMAIL_ALLOWLIST", "")
    cid = setup(client, server_mod)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [northwind_id(client, cid)]})
    assert r.json()["results"][0]["status"] == "sent" and len(mail) == 1


def test_no_email_key_shows_email_on_screen(client, server_mod, mail, monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY")
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    res = r.json()["results"][0]
    assert res["status"] == "shown_on_screen" and mail == []
    assert "/invite/" in res["email"]["bid_link"] and res["email"]["to"] == "inbox1@test.dev"
    st = client.get(f"/api/contracts/{cid}/outreach").json()["outreach"]
    assert st[0]["screen_email"]["subject"].startswith("Request for quote")
    assert proposal(client, cid)["mode"] == "shown_on_screen"
    ev = [e for e in client.get(f"/api/public/requests/{cid}/chain").json()["events"] if e["type"] == "outreach_sent"]
    assert ev and ev[0]["payload"]["mode"] == "shown_on_screen"


def test_every_send_is_chain_logged_after_approval_and_leaks_nothing(client, server_mod, mail):
    cid = setup(client, server_mod)
    proposal(client, cid)
    assert "outreach_approved" not in chain_types(client, cid)
    sid = northwind_id(client, cid)
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    ch = client.get(f"/api/public/requests/{cid}/chain").json()
    types = [e["type"] for e in ch["events"]]
    assert types.index("outreach_approved") < types.index("outreach_sent") and ch["intact"]
    blob = json.dumps(ch)
    inv, opt = links(mail[0])
    for secret in ("inbox1@test.dev", "test.dev", inv, opt, sid, "Northwind"):
        assert secret not in blob


def test_optout_get_is_harmless_post_records_and_blocks_future_sends(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    inv, opt = links(mail[0])
    client.cookies.clear()
    page = client.get(f"/api/outreach/optout/{opt}")
    assert page.status_code == 200 and "<form" in page.text
    assert client.get(f"/api/invite/{inv}").json()["state"] == "open"          # GET did not opt out
    assert client.get("/api/outreach/optout/nope").status_code == 404
    done = client.post(f"/api/outreach/optout/{opt}")
    assert done.status_code == 200 and "will not receive" in done.text
    assert client.post(f"/api/outreach/optout/{opt}").status_code == 200       # idempotent
    assert client.get(f"/api/invite/{inv}").json()["state"] == "opted_out"      # old link is dead too
    assert client.post(f"/api/invite/{inv}/bid", json={"amount": 5, "timeline": "x"}).status_code == 409
    assert "outreach_optout" in chain_types(client, cid)
    # a NEW request to the same address: skipped, nothing sent
    cid2 = post_request(client)
    sid2 = northwind_id(client, cid2)
    r = client.post(f"/api/contracts/{cid2}/outreach/approve", json={"supplier_ids": [sid2]})
    assert r.json()["results"][0]["status"] == "skipped_opted_out"
    assert len(mail) == 1


def test_invite_link_submits_exactly_one_sealed_bid_without_signup(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    inv, _ = links(mail[0])
    client.cookies.clear()                                                      # nobody is signed in
    info = client.get(f"/api/invite/{inv}").json()
    assert info["state"] == "open" and info["request"]["unit"] == "units"
    assert "target_price" not in json.dumps(info) and info["request"]["round"] == 1
    r = client.post(f"/api/invite/{inv}/bid", json={"amount": 31500, "timeline": "21 days", "notes": "n"})
    assert r.status_code == 200, r.text
    fp = r.json()["fingerprint"]
    assert len(fp) == 64 and "amount" not in r.json()
    assert client.post(f"/api/invite/{inv}/bid", json={"amount": 1, "timeline": "x"}).status_code == 409
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    rows = client.get(f"/api/bids?contract_id={cid}").json()
    assert len(rows) == 1 and rows[0]["fingerprint"] == fp and rows[0]["amount"] is None and rows[0]["sealed"]
    bid_ev = [e for e in client.get(f"/api/public/requests/{cid}/chain").json()["events"] if e["type"] == "bid"]
    assert bid_ev[0]["payload"]["via"] == "invite_link"
    close(client, cid)
    client.cookies.clear()
    after = client.get(f"/api/invite/{inv}").json()
    assert after["state"] == "used" and after["my_bid"]["amount"] == 31500 and after["my_bid"]["salt"]


def test_invite_link_rejected_after_close_and_token_not_burned_on_failure(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    inv, _ = links(mail[0])
    client.cookies.clear()
    bad = client.post(f"/api/invite/{inv}/bid", json={"amount": -5, "timeline": "x"})
    assert bad.status_code == 422
    assert client.get(f"/api/invite/{inv}").json()["state"] == "open"
    close(client, cid)
    client.cookies.clear()
    assert client.get(f"/api/invite/{inv}").json()["state"] == "closed"
    assert client.post(f"/api/invite/{inv}/bid", json={"amount": 5, "timeline": "x"}).status_code == 409
    assert client.get("/api/invite/garbage").status_code == 404


def test_outreach_closed_once_request_closes(client, server_mod, mail):
    cid = setup(client, server_mod)
    sid = northwind_id(client, cid)
    close(client, cid)
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    assert r.status_code == 409 and not [m for m in mail if "Request for quote" in m["subject"]]


def test_account_emails_obey_the_same_allowlist(client, server_mod, mail):
    import mailer
    r = run(mailer.send("stranger@elsewhere.com", "x", "<p>x</p>"))
    assert r["status"] == "blocked_not_allowlisted" and mail == []
    assert run(mailer.send("INBOX1@test.dev", "x", "<p>x</p>"))["status"] == "sent"
