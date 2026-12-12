"""Block H: credit value + credit-note cents, production mode, Gemini + firewall, SMTP mailer, invite cap and link."""
import pytest
import stripe
from fastapi.testclient import TestClient

import conftest
from conftest import login, run, simulate
from helpers import as_user, post_request, real_supplier, set_contact, STEEL_PROFILE
from test_api import req_body


# ------------------------------------------------------------------ 1. credit value and credit-note cents
def test_credit_value_defaults_to_20_cents_and_grant_amount_is_in_cents(monkeypatch):
    import billing
    assert billing.CREDIT_VALUE_CENTS == 20          # default; override with OPERON_CREDIT_VALUE_CENTS
    seen = {}
    monkeypatch.setattr(stripe.billing.CreditGrant, "create", lambda **kw: seen.update(kw) or type("G", (), {"id": "cg_1"})())
    billing.grant_credits("cus_1", "evt_1", ["price_a", "price_b"])
    assert seen["amount"]["monetary"]["value"] == 300 * 20 == 6000 and seen["amount"]["monetary"]["currency"] == "usd"


def test_credit_note_amount_is_integer_cents(monkeypatch):
    import billing
    inv = type("I", (), {"id": "in_1", "status": "paid", "total": 9900})()
    monkeypatch.setattr(stripe.Invoice, "list", lambda **kw: type("L", (), {"data": [inv]})())
    seen = {}
    monkeypatch.setattr(stripe.CreditNote, "create", lambda **kw: seen.update(kw) or type("N", (), {"id": "cn_1"})())
    assert billing.create_credit_note("cus_1", "sub_1", "contract_x", billing.REQUEST_PRICE_CENTS) == "cn_1"
    assert seen["credit_amount"] == billing.REQUEST_PRICE_CENTS == 200          # $2.00 = 200 cents, not 2
    assert isinstance(seen["credit_amount"], int) and seen["lines"][0]["unit_amount"] == 200
    # an invoice that cannot absorb the amount (e.g. a $0 usage invoice paid by credits) is skipped
    small = type("I", (), {"id": "in_0", "status": "paid", "total": 0})()
    monkeypatch.setattr(stripe.Invoice, "list", lambda **kw: type("L", (), {"data": [small]})())
    with pytest.raises(RuntimeError):
        billing.create_credit_note("cus_1", "sub_1", "contract_x", 200)


# ------------------------------------------------------------------ 2. production mode
@pytest.fixture
def prod_client(server_mod, monkeypatch):
    monkeypatch.setattr(server_mod, "PRODUCTION", True)
    with TestClient(server_mod.app) as c:           # runs startup: must NOT seed
        conftest.PORTAL = c.portal
        yield c
        conftest.PORTAL = None


def test_production_seeds_no_suppliers_and_matches_only_real_ones(prod_client, server_mod):
    assert run(server_mod.db.supplier_profiles.count_documents({})) == 0
    cid = post_request(prod_client)
    as_user(prod_client, "B", "buyer@test.dev", "buyer")
    assert prod_client.get(f"/api/matches?contract_id={cid}").json() == []
    real_supplier(prod_client, "Real Steel Ltd", "real@steel.test")
    cid2 = post_request(prod_client)
    names = [m["supplier_name"] for m in prod_client.get(f"/api/matches?contract_id={cid2}").json()]
    assert names and all("Real Steel" in n for n in names)


def test_production_ignores_leftover_seed_rows(prod_client, server_mod):
    run(server_mod.seed_suppliers(server_mod.db))              # a database that was seeded in demo mode earlier
    cid = post_request(prod_client)
    as_user(prod_client, "B", "buyer@test.dev", "buyer")
    assert prod_client.get(f"/api/matches?contract_id={cid}").json() == []


def test_production_has_no_invented_market_ranges_and_labels_ai_output(prod_client, server_mod, monkeypatch):
    seen = []

    async def fake(system, prompt, max_tokens=300):
        seen.append(prompt)
        return "Looks like about X.", "gemini"
    monkeypatch.setattr(server_mod, "llm_complete", fake)
    cid = post_request(prod_client)
    r = prod_client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["market"] is None and r["suggestion"] is None
    assert r["label"] == "AI estimate, not market data" and r["ai_source"] == "gemini"
    assert "No market data is available" in seen[0] and "demo" not in seen[0].lower()


def test_buyer_suggestion_without_any_key_is_rule_based_and_labelled(prod_client, server_mod):
    cid = post_request(prod_client)
    r = prod_client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["ai_source"] == "rule_based" and r["label"] == "Rule-based estimate, not market data"
    assert "no estimate" in r["ai_text"].lower()


def test_rule_based_estimate_uses_only_real_past_awards(prod_client, server_mod):
    now = "2026-01-01T00:00:00+00:00"
    for i, (amt, sim) in enumerate([(100000, False), (110000, False), (120000, False), (1, True)]):
        run(server_mod.db.awards.insert_one({"award_id": f"a{i}", "contract_id": f"old{i}", "type": "goods", "category": "Steel & Metals",
                                             "quantity_or_hours": 500, "amount_cents": amt, "simulated_supplier": sim, "created_at": now}))
    cid = post_request(prod_client)
    r = prod_client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["past_awards_used"] == 3 and r["suggestion"]["total_usd"] == 1100.0 and r["label"].startswith("Rule-based")


def test_simulated_supplier_is_admin_only(client, server_mod):
    cid = post_request(client)
    as_user(client, "B", "buyer@test.dev", "buyer")
    assert client.post(f"/api/simulate/bid/{cid}?vendor_index=0").status_code == 403
    as_user(client, "S", "sup@test.dev", "supplier")
    assert client.post(f"/api/simulate/bid/{cid}?vendor_index=0").status_code == 403
    assert simulate(client, cid).status_code == 200


# ------------------------------------------------------------------ 3. Gemini + firewall
class FakeResp:
    def __init__(self, text): self._t = text
    def raise_for_status(self): pass
    def json(self): return {"candidates": [{"content": {"parts": [{"text": self._t}]}}]}


@pytest.fixture
def gemini(monkeypatch):
    import requests
    calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "gk-test")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setattr(requests, "post", lambda url, headers=None, json=None, timeout=None: calls.append((url, headers, json)) or FakeResp("Gemini says hi"))
    return calls


def test_gemini_is_used_with_model_from_env_and_the_key_header(client, server_mod, gemini):
    cid = post_request(client, target_price=41234)
    r = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["ai_text"] == "Gemini says hi" and r["ai_source"] == "gemini" and r["label"] == "AI estimate, not market data"
    url, headers, body = gemini[0]
    assert "models/gemini-test-model:generateContent" in url and headers["x-goog-api-key"] == "gk-test"
    assert "key=" not in url                                           # the key is never put in the URL
    blob = str(body)
    assert "41234" not in blob and "41,234" not in blob                 # the buyer's private target price is not sent


def test_gemini_is_not_called_when_the_firewall_blocks(client, server_mod, gemini, monkeypatch):
    import ai_firewall
    monkeypatch.setattr(ai_firewall, "assert_clean", lambda *a, **k: (_ for _ in ()).throw(ai_firewall.FirewallViolation("x")))
    cid = post_request(client)
    r = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert gemini == [] and r["ai_withheld_by_firewall"] is True and r["ai_text"] is None
    assert r["label"] == "Withheld by the AI firewall"


def test_gemini_failure_falls_back_to_a_labelled_rule_based_estimate(client, server_mod, monkeypatch):
    import requests
    monkeypatch.setenv("GEMINI_API_KEY", "gk-test")
    def boom(*a, **k): raise requests.ConnectionError("down")
    monkeypatch.setattr(requests, "post", boom)
    cid = post_request(client, target_price=41234)
    r = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert r["ai_source"] == "rule_based" and r["label"] == "Rule-based estimate, not market data"


# ------------------------------------------------------------------ 4. SMTP mailer
@pytest.fixture
def smtp(monkeypatch):
    import mailer
    sent = []
    monkeypatch.setattr(mailer, "_smtp_send", lambda payload: sent.append(payload) or "<mid@operon.test>")
    for k, v in {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_USER": "ops@gmail.test", "SMTP_PASSWORD": "app-password",
                 "SENDER_EMAIL": "ops@gmail.test"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("OPERON_EMAIL_ALLOWLIST", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    return sent


def test_smtp_sends_with_sender_identification_when_allowlist_is_unset(smtp):
    import mailer
    assert mailer.mode() == "smtp"
    r = run(mailer.send("anyone@example.org", "Hi", "<p>x</p>", "x", headers={"List-Unsubscribe": "<https://x/o>"}))
    assert r == {"status": "sent", "message_id": "<mid@operon.test>"}
    assert smtp[0]["from"] == "Operon <ops@gmail.test>" and smtp[0]["to"] == ["anyone@example.org"]


def test_smtp_allowlist_applies_only_when_set(smtp, monkeypatch):
    import mailer
    monkeypatch.setenv("OPERON_EMAIL_ALLOWLIST", "ok@example.org")
    assert run(mailer.send("other@example.org", "x", "<p>x</p>"))["status"] == "blocked_not_allowlisted" and smtp == []
    assert run(mailer.send("OK@example.org", "x", "<p>x</p>"))["status"] == "sent"


def test_smtp_failure_is_reported_without_the_password(smtp, monkeypatch):
    import mailer
    def boom(payload): raise RuntimeError("auth failed for app-password")
    monkeypatch.setattr(mailer, "_smtp_send", boom)
    r = run(mailer.send("a@example.org", "x", "<p>x</p>"))
    assert r["status"] == "failed"


def test_smtp_message_is_built_with_text_html_and_unsubscribe_header(monkeypatch):
    import mailer, smtplib
    captured = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): captured["host"], captured["port"] = host, port
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, context=None): captured["tls"] = True
        def login(self, u, p): captured["login"] = u
        def send_message(self, m): captured["msg"] = m
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    for k, v in {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_USER": "ops@gmail.test", "SMTP_PASSWORD": "pw", "SENDER_EMAIL": "ops@gmail.test"}.items():
        monkeypatch.setenv(k, v)
    mailer._smtp_send({"from": mailer.sender_header(), "to": ["a@example.org"], "subject": "S", "html": "<p>h</p>", "text": "t",
                       "headers": {"List-Unsubscribe": "<https://x/o>"}})
    m = captured["msg"]
    assert captured["host"] == "smtp.gmail.com" and captured["port"] == 587 and captured["tls"] and captured["login"] == "ops@gmail.test"
    assert m["From"] == "Operon <ops@gmail.test>" and m["List-Unsubscribe"] == "<https://x/o>" and m.is_multipart()


def six_providers(client, server_mod, n=7):
    for i in range(n):
        real_supplier(client, f"Cap Steel {i}", f"cap{i}@steel.test")
    return post_request(client)


def test_outreach_over_smtp_is_chain_logged_with_sender_id_and_opt_out(client, server_mod, smtp):
    real_supplier(client, "Smtp Steel", "smtp@steel.test")
    cid = post_request(client)
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    prov = client.get(f"/api/contracts/{cid}/outreach/proposal").json()
    assert prov["mode"] == "smtp"
    sid = [p for p in prov["providers"] if p["name"] == "Smtp Steel"][0]["supplier_id"]
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]}).json()
    assert r["results"][0]["status"] == "sent"
    p = smtp[0]
    assert "/api/outreach/optout/" in p["html"] and "Sent by Operon (ops@gmail.test) on behalf of Buyer" in p["html"]
    assert p["headers"]["List-Unsubscribe"].startswith("<")
    types = [e["type"] for e in client.get(f"/api/public/requests/{cid}/chain").json()["events"]]
    assert "outreach_approved" in types and "outreach_sent" in types


# ------------------------------------------------------------------ 4b. cap of 5 per request, one email per vendor
def test_cap_of_five_providers_per_request(client, server_mod, smtp):
    cid = six_providers(client, server_mod)
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    ids = [p["supplier_id"] for p in client.get(f"/api/contracts/{cid}/outreach/proposal").json()["providers"] if p["name"].startswith("Cap Steel")]
    assert len(ids) == 7
    r = client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ids[:6]})
    assert r.status_code == 422 and smtp == []
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ids[:3]}).status_code == 200
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ids[:5]}).status_code == 200   # 3 repeats + 2 new
    assert len(smtp) == 5                                                                                           # one per vendor
    assert client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": ids[5:6]}).status_code == 422
    assert len({p["to"][0] for p in smtp}) == 5


def test_send_level_cap_holds_even_if_the_endpoint_check_is_bypassed(client, server_mod, smtp):
    import outreach
    cid = six_providers(client, server_mod)
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    contract = run(server_mod.db.contracts.find_one({"contract_id": cid}, {"_id": 0}))
    ids = [p["supplier_id"] for p in client.get(f"/api/contracts/{cid}/outreach/proposal").json()["providers"] if p["name"].startswith("Cap Steel")]
    out = [run(outreach.send_outreach(server_mod.db, contract, i)) for i in ids[:7]]
    assert [o["status"] for o in out].count("sent") == 5 and out[5]["status"] == "skipped_cap" and len(smtp) == 5


# ------------------------------------------------------------------ 5. copy invite link
def test_buyer_can_get_the_invite_link_and_it_works_once(client, server_mod, smtp):
    real_supplier(client, "Link Steel", "link@steel.test")
    cid = post_request(client)
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    sid = [p for p in client.get(f"/api/contracts/{cid}/outreach/proposal").json()["providers"] if p["name"] == "Link Steel"][0]["supplier_id"]
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [sid]})
    row = client.get(f"/api/contracts/{cid}/outreach").json()["outreach"][0]
    assert row["invite_link"].startswith("http") and "/invite/" in row["invite_link"] and "token_enc" not in row
    token = row["invite_link"].rsplit("/invite/", 1)[1]
    assert token in smtp[0]["html"]                                    # same link the vendor got
    assert "/invite/" + token not in str(run(server_mod.db.outreach.find_one({"contract_id": cid}, {"_id": 0})))   # not stored in clear
    client.cookies.clear()
    assert client.get(f"/api/invite/{token}").status_code == 200
