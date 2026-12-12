"""Shared builders for the outreach / rounds / anchor / service tests."""
import asyncio
import re
from datetime import datetime, timedelta, timezone

from conftest import login
from test_api import req_body

STEEL_PROFILE = {"offers": {"goods_categories": ["Steel & Metals"], "service_categories": []},
                 "city": "Sheffield", "country": "United Kingdom", "latitude": 53.38, "longitude": -1.47,
                 "capacity": 5000, "unit_cost": 60, "margin_pct": 15}


from conftest import run  # noqa: E402,F401  (runs on the app's own event loop)


def as_user(client, name, email, role):
    client.cookies.clear()
    return login(client, name, email, role)["user"]


def real_supplier(client, name, email, profile=None):
    """A signed-up supplier with a profile. Create BEFORE the request so matching picks them up."""
    u = as_user(client, name, email, "supplier")
    r = client.post("/api/suppliers/profile", json={**(profile or STEEL_PROFILE), "company_name": name})
    assert r.status_code == 200, r.text
    return u["user_id"]


def post_request(client, buyer_email="buyer@test.dev", **kw):
    as_user(client, "Buyer", buyer_email, "buyer")
    r = client.post("/api/contracts", json=req_body(**kw))
    assert r.status_code == 200, r.text
    return r.json()["contract_id"]


def bid(client, email, cid, amount, timeline="14 days", notes="note"):
    as_user(client, "x", email, "supplier")
    return client.post("/api/bids", json={"contract_id": cid, "amount": amount, "timeline": timeline, "notes": notes})


def close(client, cid, buyer_email="buyer@test.dev"):
    as_user(client, "Buyer", buyer_email, "buyer")
    r = client.post(f"/api/contracts/{cid}/close")
    assert r.status_code == 200, r.text


def set_contact(server_mod, company, email):
    run(server_mod.db.supplier_profiles.update_one({"company_name": company}, {"$set": {"contact_email": email}}))


def links(payload):
    """(invite_token, optout_token) found in a captured email."""
    body = payload["html"]
    inv = re.search(r"/invite/([A-Za-z0-9_-]+)", body)
    opt = re.search(r"/api/outreach/optout/([A-Za-z0-9_-]+)", body)
    return (inv.group(1) if inv else None), (opt.group(1) if opt else None)


def iso_in(**kw):
    return (datetime.now(timezone.utc) + timedelta(**kw)).isoformat()
