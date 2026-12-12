"""Supplier matching: filter by reach first, then score category, capacity, rating."""
import math
from typing import Any, Dict, List, Optional, Tuple

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


def in_reach(request: Dict[str, Any], supplier: Dict[str, Any]) -> Tuple[bool, Optional[float], str]:
    """Return (passes, distance_km_or_None, reason). Pure reach filter, no scoring."""
    reach = request.get("reach") or {"type": "global"}
    rtype = reach.get("type", "global")
    dist = None
    if request.get("buyer_latitude") is not None and request.get("buyer_longitude") is not None \
            and supplier.get("latitude") is not None and supplier.get("longitude") is not None:
        dist = haversine_km(request["buyer_latitude"], request["buyer_longitude"],
                            supplier["latitude"], supplier["longitude"])

    if rtype == "global":
        return True, dist, "global reach"
    if rtype == "radius":
        radius = reach.get("radius_km")
        if radius is None or dist is None:
            return False, dist, "radius reach needs radius_km and coordinates on both sides"
        ok = dist <= float(radius)
        return ok, dist, f"{dist:.0f} km away (limit {float(radius):.0f} km)"
    if rtype == "city":
        city = _norm(reach.get("city") or request.get("buyer_city"))
        ok = bool(city) and _norm(supplier.get("city")) == city
        return ok, dist, f"city {supplier.get('city')}"
    if rtype == "region":
        region = _norm(reach.get("region") or request.get("buyer_region"))
        ok = bool(region) and _norm(supplier.get("region")) == region
        return ok, dist, f"region {supplier.get('region')}"
    if rtype == "country":
        country = _norm(reach.get("country") or request.get("buyer_country"))
        ok = bool(country) and _norm(supplier.get("country")) == country
        return ok, dist, f"country {supplier.get('country')}"
    if rtype == "countries":
        wanted = {_norm(c) for c in (reach.get("countries") or [])}
        ok = _norm(supplier.get("country")) in wanted
        return ok, dist, f"country {supplier.get('country')}"
    return False, dist, f"unknown reach type {rtype}"


def _offered(request: Dict[str, Any], supplier: Dict[str, Any]) -> List[str]:
    offers = supplier.get("offers") or {}
    key = "goods_categories" if request.get("type", "goods") == "goods" else "service_categories"
    return list(offers.get(key) or [])


def category_score(request: Dict[str, Any], supplier: Dict[str, Any]) -> Tuple[float, Optional[str]]:
    """0-50. Needs the supplier to offer this request type; best category hit scores highest."""
    cats = _offered(request, supplier)
    if not cats:
        return 0.0, None
    text = " ".join([_norm(request.get("category")), _norm(request.get("product")), _norm(request.get("scope"))])
    wanted = _norm(request.get("category"))
    best, best_cat = 0.0, None
    for c in cats:
        cn = _norm(c)
        if wanted and cn == wanted:
            s = 50.0
        elif cn and cn in text:
            s = 40.0
        else:
            tokens = [t for t in cn.replace("&", " ").replace("/", " ").split() if len(t) > 3]
            hits = sum(1 for t in tokens if t in text)
            s = 25.0 * hits / len(tokens) if tokens and hits else 0.0
        if s > best:
            best, best_cat = s, c
    return best, best_cat


def capacity_score(request: Dict[str, Any], supplier: Dict[str, Any]) -> float:
    """0-20. Full marks if supplier capacity covers quantity/hours, partial otherwise."""
    need = request.get("quantity_or_hours") or 0
    cap = supplier.get("capacity") or 0
    if need <= 0:
        return 10.0
    return 20.0 * min(1.0, cap / need)


def rating_score(supplier: Dict[str, Any]) -> float:
    """0-30 from a 0-5 rating."""
    return 30.0 * max(0.0, min(5.0, supplier.get("rating") or 0.0)) / 5.0


def match_suppliers(request: Dict[str, Any], suppliers: List[Dict[str, Any]],
                    min_score: float = 20.0) -> List[Dict[str, Any]]:
    """Reach filter -> category must hit -> score. Returns best first."""
    results = []
    for s in suppliers:
        ok, dist, reach_note = in_reach(request, s)
        if not ok:
            continue
        cat, cat_name = category_score(request, s)
        if cat <= 0:
            continue
        cap = capacity_score(request, s)
        rat = rating_score(s)
        total = cat + cap + rat
        if total < min_score:
            continue
        results.append({
            "supplier": s,
            "score": round(total, 1),
            "distance_km": round(dist, 1) if dist is not None else None,
            "breakdown": {"category": round(cat, 1), "capacity": round(cap, 1), "rating": round(rat, 1)},
            "reasons": f"{cat_name}; {reach_note}; capacity {s.get('capacity')}; rating {s.get('rating')}",
        })
    results.sort(key=lambda r: r["score"], reverse=True)
    return results
