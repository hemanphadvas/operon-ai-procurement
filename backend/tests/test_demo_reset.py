"""Demo reset: clean state, admin-only, demo-mode only, CLI refuses without confirmation."""
import os
import subprocess
import sys

from helpers import as_user, bid, close, post_request, real_supplier, run

A, C = "inbox1@test.dev", "buyer@test.dev"
BACKEND = os.path.dirname(os.path.dirname(__file__))


def populate(client):
    real_supplier(client, "Supplier A", A)
    cid = post_request(client)
    bid(client, A, cid, 5000)
    close(client, cid)
    return cid


def counts(server_mod):
    d = server_mod.db
    return {n: run(d[n].count_documents({})) for n in ("contracts", "bids", "matches", "chain_events", "awards", "inbox", "outreach", "anchors")}


def test_reset_endpoint_leaves_two_buyers_seeds_and_no_requests(client, server_mod, mail, monkeypatch):
    populate(client)
    run(server_mod.db.stripe_events.insert_one({"event_id": "evt_keep"}))
    assert counts(server_mod)["contracts"] == 1
    monkeypatch.setattr(server_mod, "DEMO_MODE", True)
    admin = as_user(client, "Admin", "admin@test.dev", "admin")
    r = client.post("/api/admin/demo-reset")
    assert r.status_code == 200, r.text
    out = r.json()
    assert all(v == 0 for v in counts(server_mod).values())
    users = run(server_mod.db.users.find({}, {"_id": 0}).to_list(100))
    roles = sorted((u["role"], bool(u.get("seeded"))) for u in users)
    assert roles.count(("buyer", False)) == 2 and roles.count(("supplier", True)) == 15 and ("supplier", False) not in roles
    assert [u for u in users if u["user_id"] == admin["user_id"]]            # the admin who pressed it stays signed in
    assert client.get("/api/auth/me").status_code == 200
    assert run(server_mod.db.stripe_events.count_documents({"event_id": "evt_keep"})) == 1
    assert out["deleted"]["contracts"] == 1 and len(out["buyers"]) == 2
    # seed suppliers are mapped onto the allowlisted test inboxes, so outreach can really be tested
    prof = run(server_mod.db.supplier_profiles.find_one({"company_name": "Northwind Steel Ltd"}, {"_id": 0}))
    assert prof["contact_email"] in ("inbox1@test.dev", "inbox2@test.dev", "buyer@test.dev") and prof["contact_is_demo_inbox"]
    # and a second reset is a no-op that does not duplicate anything
    client.post("/api/admin/demo-reset")
    assert run(server_mod.db.users.count_documents({"role": "buyer"})) == 2
    assert run(server_mod.db.supplier_profiles.count_documents({"seeded": True})) == 15


def test_reset_refused_for_non_admin_and_outside_demo_mode(client, server_mod, monkeypatch):
    as_user(client, "Buyer", C, "buyer")
    monkeypatch.setattr(server_mod, "DEMO_MODE", True)
    assert client.post("/api/admin/demo-reset").status_code == 403
    as_user(client, "Admin", "admin@test.dev", "admin")
    monkeypatch.setattr(server_mod, "DEMO_MODE", False)
    assert client.post("/api/admin/demo-reset").status_code == 403
    client.cookies.clear()
    assert client.post("/api/admin/demo-reset").status_code == 401


def test_reset_without_allowlist_leaves_providers_without_contacts(client, server_mod, monkeypatch):
    monkeypatch.setenv("OPERON_EMAIL_ALLOWLIST", "")
    monkeypatch.setattr(server_mod, "DEMO_MODE", True)
    as_user(client, "Admin", "admin@test.dev", "admin")
    out = client.post("/api/admin/demo-reset").json()
    assert out["seed_contacts_mapped_to_allowlist"] is False
    assert run(server_mod.db.supplier_profiles.count_documents({"contact_email": {"$exists": True}})) == 0
    assert sorted(b["email"] for b in out["buyers"]) == ["demo.buyer1@example.com", "demo.buyer2@example.com"]


def test_cli_refuses_without_demo_mode_or_confirmation():
    env = {k: v for k, v in os.environ.items() if k != "OPERON_DEMO_MODE"}
    env["MONGO_URL"] = "mongodb://127.0.0.1:1"          # unreachable on purpose: a refusal must not even connect
    a = subprocess.run([sys.executable, "demo_reset.py", "--yes"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert a.returncode == 2 and "OPERON_DEMO_MODE" in a.stdout
    env["OPERON_DEMO_MODE"] = "true"
    b = subprocess.run([sys.executable, "demo_reset.py"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert b.returncode == 2 and "--yes" in b.stdout
