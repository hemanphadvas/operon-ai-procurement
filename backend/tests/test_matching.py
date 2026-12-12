from matching import haversine_km, match_suppliers, in_reach
from seed import SUPPLIERS


def sup(name, city, country, lat, lon, goods=(), services=(), cap=1000, rating=4.0, region=None):
    return {"user_id": name, "city": city, "region": region or city, "country": country,
            "latitude": lat, "longitude": lon, "capacity": cap, "rating": rating,
            "offers": {"goods_categories": list(goods), "service_categories": list(services)}}


def test_haversine_known_distances():
    assert abs(haversine_km(51.5074, -0.1278, 48.8566, 2.3522) - 344) < 3      # London-Paris
    assert abs(haversine_km(51.5074, -0.1278, 40.7128, -74.0060) - 5570) < 25  # London-NYC
    assert haversine_km(10, 10, 10, 10) == 0


REQ = {"type": "goods", "category": "Steel & Metals", "product": "Steel beams", "scope": "S355 beams",
       "quantity_or_hours": 1000, "buyer_latitude": 53.4808, "buyer_longitude": -2.2426,  # Manchester
       "buyer_city": "Manchester", "buyer_country": "United Kingdom", "reach": {"type": "radius", "radius_km": 100}}


def test_radius_excludes_out_of_range():
    near = sup("Sheffield", "Sheffield", "United Kingdom", 53.3811, -1.4701, goods=["Steel & Metals"])  # ~55 km
    far = sup("Chicago", "Chicago", "United States", 41.8781, -87.6298, goods=["Steel & Metals"])
    out = match_suppliers(REQ, [near, far])
    assert [m["supplier"]["user_id"] for m in out] == ["Sheffield"]
    assert 40 < out[0]["distance_km"] < 70


def test_radius_boundary_and_missing_coords():
    s = sup("A", "X", "UK", 53.4808, -1.0, goods=["Steel & Metals"])
    d = haversine_km(53.4808, -2.2426, 53.4808, -1.0)
    assert in_reach({**REQ, "reach": {"type": "radius", "radius_km": d + 1}}, s)[0]
    assert not in_reach({**REQ, "reach": {"type": "radius", "radius_km": d - 1}}, s)[0]
    assert not in_reach(REQ, {**s, "latitude": None})[0]


def test_other_reach_types():
    uk = sup("uk", "London", "United Kingdom", 51.5, -0.1, goods=["Steel & Metals"], region="England")
    de = sup("de", "Stuttgart", "Germany", 48.8, 9.2, goods=["Steel & Metals"])
    us = sup("us", "Chicago", "United States", 41.9, -87.6, goods=["Steel & Metals"])
    ids = lambda reach: sorted(m["supplier"]["user_id"] for m in match_suppliers({**REQ, "reach": reach}, [uk, de, us]))
    assert ids({"type": "global"}) == ["de", "uk", "us"]
    assert ids({"type": "country", "country": "Germany"}) == ["de"]
    assert ids({"type": "countries", "countries": ["Germany", "United States"]}) == ["de", "us"]
    assert ids({"type": "city", "city": "London"}) == ["uk"]
    assert ids({"type": "region", "region": "England"}) == ["uk"]


def test_goods_vs_service_offers_respected():
    svc_only = sup("svc", "Sheffield", "UK", 53.38, -1.47, services=["Steel & Metals"])
    assert match_suppliers(REQ, [svc_only]) == []
    assert len(match_suppliers({**REQ, "type": "service"}, [svc_only])) == 1


def test_score_orders_by_category_capacity_rating():
    a = sup("a", "S", "UK", 53.4, -1.5, goods=["Steel & Metals"], cap=100, rating=3.0)
    b = sup("b", "S", "UK", 53.4, -1.5, goods=["Steel & Metals"], cap=5000, rating=4.8)
    out = match_suppliers(REQ, [a, b])
    assert [m["supplier"]["user_id"] for m in out] == ["b", "a"]
    assert out[0]["breakdown"]["capacity"] == 20.0


def test_seed_has_15_global_suppliers_both_types():
    assert len(SUPPLIERS) == 15
    assert any(s[6] for s in SUPPLIERS) and any(s[7] for s in SUPPLIERS)
    assert {s[3] for s in SUPPLIERS} >= {"United Kingdom", "United States", "Germany", "China", "Japan"}
