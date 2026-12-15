"""Validate the exact Stripe request shapes against stripe-mock (Stripe's OpenAPI-validating mock server).
Skipped unless STRIPE_MOCK_URL is set, e.g. STRIPE_MOCK_URL=http://localhost:12111.
This checks parameter names/types only. It is NOT real Stripe: no state, no billing behaviour."""
import os
import pytest
import stripe

URL = os.environ.get("STRIPE_MOCK_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STRIPE_MOCK_URL not set")


@pytest.fixture(autouse=True)
def mock_stripe(monkeypatch):
    monkeypatch.setattr(stripe, "api_base", URL)
    monkeypatch.setattr(stripe, "api_key", "sk_test_mock")
    # force the "create" branches by pretending nothing exists yet
    empty = lambda *a, **k: stripe.ListObject.construct_from({"object": "list", "data": [], "has_more": False}, "k")
    monkeypatch.setattr(stripe.Price, "list", staticmethod(empty))
    monkeypatch.setattr(stripe.Product, "list", staticmethod(empty))
    monkeypatch.setattr(stripe.billing.Meter, "list", staticmethod(empty))


def test_meters_products_prices_create_requests_are_valid():
    import billing
    prices = billing.ensure_prices()
    assert set(prices) == {"flat", "requests", "quotes"} and all(prices.values())


def test_meter_create_is_sum_aggregation(monkeypatch):
    import billing
    seen = {}
    real = stripe.billing.Meter.create
    monkeypatch.setattr(stripe.billing.Meter, "create", staticmethod(lambda **kw: seen.update(kw) or real(**kw)))
    billing.ensure_meter("OPERON_requests_posted")
    assert seen["default_aggregation"] == {"formula": "sum"} and seen["event_name"] == "OPERON_requests_posted"


def test_checkout_session_with_flat_and_two_metered_lines():
    import billing
    s = billing.create_checkout_session({"user_id": "u1"}, "cus_1", {"flat": "price_1", "requests": "price_2", "quotes": "price_3"}, "http://x")
    assert s.url


def test_meter_event_credit_grant_balance_preview():
    import billing
    assert billing.send_meter_event("OPERON_requests_posted", "cus_1", "operon_request_c1")
    assert billing.grant_credits("cus_1", "evt_1", ["price_a", "price_b"])
    assert "available_cents" in billing.credit_balance("cus_1", ["price_a", "price_b"])
    assert "total_cents" in billing.invoice_preview("cus_1", "sub_1")


def test_credit_note_request_is_valid(monkeypatch):
    import billing
    inv = stripe.Invoice.construct_from({"id": "in_1", "status": "paid", "total": 9900}, "k")
    monkeypatch.setattr(stripe.Invoice, "list", staticmethod(lambda **kw: type("L", (), {"data": [inv]})()))
    assert billing.create_credit_note("cus_1", "sub_1", "contract_1", 200).startswith("cn_")


def test_award_invoice_request_shapes_are_valid():
    import billing
    award = {"award_id": "award_1", "contract_id": "contract_1", "po_number": "PO-1", "tax_id": "GB123",
             "fee_cents": 50000, "amount_cents": 9876543}
    inv = billing.create_award_invoice("cus_1", award)
    assert inv["status"] == "created" and inv["invoice_id"]
