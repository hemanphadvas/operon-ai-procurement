"""A service request end to end: hours, service categories, reach filter, sealed bids, award, invoice."""
import hashlib
import json

from helpers import as_user, bid, close, links, post_request, real_supplier, run, set_contact

MANCHESTER = dict(buyer_latitude=53.4808, buyer_longitude=-2.2426, buyer_city="Manchester",
                  buyer_region="England", buyer_country="United Kingdom", location="Manchester, UK")


def service_body(**kw):
    b = dict(product="Freight forwarding, UK to EU", type="service", category="Logistics & Freight",
             scope="Weekly pallet collections from Manchester, customs paperwork included",
             quantity_or_hours=120, target_price=9000, timeline="Start in 2 weeks",
             reach={"type": "radius", "radius_km": 300}, **MANCHESTER)
    b.update(kw)
    return b


def post_service(client, **kw):
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    r = client.post("/api/contracts", json=service_body(**kw))
    assert r.status_code == 200, r.text
    return r.json()


def matched_names(client, cid):
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    return sorted(m["supplier_name"] for m in client.get(f"/api/matches?contract_id={cid}").json())


def test_service_request_stores_hours_and_service_category(client):
    c = post_service(client)
    assert c["type"] == "service" and c["quantity_or_hours"] == 120 and c["category"] == "Logistics & Freight"
    assert c["target_price"] == 9000 and c["round"] == 1


def test_only_service_providers_in_reach_match(client):
    c = post_service(client)                                              # 300 km from Manchester
    names = matched_names(client, c["contract_id"])
    assert names == ["Thames Logistics Group"]                            # London ~260 km, offers the service
    # Pennine Electronics is in Manchester but sells goods only; Hamburg Freight offers it but is ~900 km away


def test_reach_filter_changes_the_service_result(client):
    wide = post_service(client, reach={"type": "radius", "radius_km": 1500})["contract_id"]
    assert set(matched_names(client, wide)) == {"Thames Logistics Group", "Hamburg Freight Partners"}
    country = post_service(client, reach={"type": "country", "country": "Germany"})["contract_id"]
    assert matched_names(client, country) == ["Hamburg Freight Partners"]
    nearby = post_service(client, reach={"type": "radius", "radius_km": 50})["contract_id"]
    assert matched_names(client, nearby) == []


def test_goods_categories_do_not_match_a_service_request(client):
    c = post_service(client, category="Steel & Metals", product="On-site welding crew", scope="Structural welding labour")
    assert matched_names(client, c["contract_id"]) == []


def test_service_end_to_end_sealed_bid_reveal_award_invoice(client, server_mod, mail, monkeypatch):
    prof = {"offers": {"goods_categories": [], "service_categories": ["Logistics & Freight"]},
            "city": "Leeds", "country": "United Kingdom", "latitude": 53.80, "longitude": -1.55,
            "capacity": 4000, "unit_cost": 55, "margin_pct": 20}
    real_supplier(client, "Leeds Haulage", "inbox1@test.dev", prof)
    cid = post_service(client)["contract_id"]
    assert "Leeds Haulage" in matched_names(client, cid)
    r = bid(client, "inbox1@test.dev", cid, 7800, timeline="2 weeks", notes="hourly rate 65")
    assert r.status_code == 200 and r.json()["amount"] is None and r.json()["sealed"]
    sug = client.get(f"/api/ai/supplier-bid-suggestion/{cid}").json()      # supplier session is still active
    assert sug["computed"]["cost_total_usd"] == 55 * 120 and sug["computed"]["cost_plus_total_usd"] == 7920.0
    as_user(client, "Buyer", "buyer@test.dev", "buyer")
    price = client.get(f"/api/ai/buyer-price-suggestion/{cid}").json()
    assert price["market"]["unit"] if "unit" in price["market"] else True
    assert price["suggestion"]["total_usd"] == round(price["suggestion"]["unit_usd"] * 120, 2)
    close(client, cid)
    row = client.get(f"/api/bids?contract_id={cid}").json()[0]
    spec = json.dumps(["operon-bid-v1", cid, row["supplier_id"], 780000, row["timeline"], row["notes"], row["salt"]],
                      separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(spec.encode()).hexdigest() == row["fingerprint"]
    class Fake:
        called = []
    def fake_invoice(customer_id, award):
        Fake.called.append(award)
        return {"invoice_id": "in_svc", "status": "created", "invoice_status": "open", "hosted_invoice_url": "https://x"}
    monkeypatch.setattr(server_mod.billing, "create_customer", lambda u: "cus_svc")
    monkeypatch.setattr(server_mod.billing, "create_award_invoice", fake_invoice)
    monkeypatch.setattr(server_mod.stripe, "api_key", "sk_test_fake")
    a = client.post(f"/api/contracts/{cid}/award", json={"bid_id": row["bid_id"], "po_number": "PO-S1", "tax_id": "GB9"}).json()
    assert a["type"] == "service" and a["quantity_or_hours"] == 120 and a["amount_cents"] == 780000
    assert a["fee_cents"] == 7800 and a["invoice"]["invoice_id"] == "in_svc"
    assert Fake.called[0]["type"] == "service"


def test_service_invite_email_says_hours(client, server_mod, mail):
    set_contact(server_mod, "Thames Logistics Group", "inbox1@test.dev")
    cid = post_service(client)["contract_id"]
    p = client.get(f"/api/contracts/{cid}/outreach/proposal").json()["providers"]
    assert [r["name"] for r in p] == ["Thames Logistics Group"]
    client.post(f"/api/contracts/{cid}/outreach/approve", json={"supplier_ids": [p[0]["supplier_id"]]})
    assert "Quantity (hours)" in mail[0]["html"] and "Quantity (units)" not in mail[0]["html"]
    inv, _ = links(mail[0])
    client.cookies.clear()
    assert client.get(f"/api/invite/{inv}").json()["request"]["unit"] == "hours"
