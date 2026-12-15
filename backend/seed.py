"""Seed data: ~15 global suppliers (goods + services), USD. Idempotent upsert by email."""
import uuid
from datetime import datetime, timezone

# name, city, region, country, lat, lon, goods, services, capacity, rating
SUPPLIERS = [
    ("Northwind Steel Ltd", "Sheffield", "England", "United Kingdom", 53.3811, -1.4701,
     ["Steel & Metals", "Industrial Fasteners"], [], 50000, 4.5),
    ("Thames Logistics Group", "London", "England", "United Kingdom", 51.5074, -0.1278,
     [], ["Logistics & Freight", "Warehousing"], 4000, 4.3),
    ("Pennine Electronics", "Manchester", "England", "United Kingdom", 53.4808, -2.2426,
     ["Electronics", "Packaging"], [], 20000, 4.1),
    ("Lakeshore Industrial Supply", "Chicago", "Illinois", "United States", 41.8781, -87.6298,
     ["Steel & Metals", "Industrial Machinery", "Industrial Fasteners"], [], 80000, 4.6),
    ("Bayline Software Services", "San Francisco", "California", "United States", 37.7749, -122.4194,
     [], ["Software Development", "IT Consulting"], 6000, 4.7),
    ("Gulf Coast Chemicals", "Houston", "Texas", "United States", 29.7604, -95.3698,
     ["Chemicals", "Plastics & Polymers"], [], 120000, 4.2),
    ("Empire Facility Services", "New York", "New York", "United States", 40.7128, -74.0060,
     [], ["Facilities Maintenance", "Cleaning Services"], 8000, 4.0),
    ("Rhein Maschinenbau GmbH", "Stuttgart", "Baden-Wuerttemberg", "Germany", 48.7758, 9.1829,
     ["Industrial Machinery", "Steel & Metals"], ["Engineering Services"], 30000, 4.8),
    ("Hamburg Freight Partners", "Hamburg", "Hamburg", "Germany", 53.5511, 9.9937,
     [], ["Logistics & Freight", "Customs Brokerage"], 5000, 4.4),
    ("Lyon Textiles SAS", "Lyon", "Auvergne-Rhone-Alpes", "France", 45.7640, 4.8357,
     ["Textiles", "Packaging"], [], 40000, 4.0),
    ("Rotterdam Packaging BV", "Rotterdam", "South Holland", "Netherlands", 51.9244, 4.4777,
     ["Packaging", "Plastics & Polymers"], ["Warehousing"], 60000, 4.3),
    ("Shenzhen Circuit Works", "Shenzhen", "Guangdong", "China", 22.5431, 114.0579,
     ["Electronics", "Plastics & Polymers"], [], 200000, 4.4),
    ("Singapore Marine Services", "Singapore", "Singapore", "Singapore", 1.3521, 103.8198,
     [], ["Logistics & Freight", "Marine Surveying"], 3000, 4.6),
    ("Osaka Precision Parts", "Osaka", "Kansai", "Japan", 34.6937, 135.5023,
     ["Industrial Machinery", "Electronics", "Industrial Fasteners"], [], 25000, 4.9),
    ("Seoul Digital Studio", "Seoul", "Seoul", "South Korea", 37.5665, 126.9780,
     [], ["Software Development", "Design & Branding"], 7000, 4.5),
]

GOODS_CATEGORIES = sorted({c for s in SUPPLIERS for c in s[6]})
SERVICE_CATEGORIES = sorted({c for s in SUPPLIERS for c in s[7]})

# City presets for the buyer form (name, region, country, lat, lon)
CITY_PRESETS = sorted({(s[1], s[2], s[3], s[4], s[5]) for s in SUPPLIERS})


def _email(name: str) -> str:
    return name.lower().replace(" ", ".").replace("&", "and") + "@seed.operon.test"


async def seed_suppliers(db) -> int:
    """Insert missing seed suppliers. Returns number inserted."""
    inserted = 0
    for name, city, region, country, lat, lon, goods, services, cap, rating in SUPPLIERS:
        email = _email(name)
        user = await db.users.find_one({"email": email}, {"_id": 0})
        if user:
            continue
        user_id = f"seed_{uuid.uuid4().hex[:10]}"
        await db.users.insert_one({
            "user_id": user_id, "email": email, "name": name, "picture": None,
            "role": "supplier", "company_name": name, "seeded": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        await db.supplier_profiles.insert_one({
            "user_id": user_id, "company_name": name,
            "city": city, "region": region, "country": country,
            "location": f"{city}, {country}",
            "latitude": lat, "longitude": lon,
            "offers": {"goods_categories": goods, "service_categories": services},
            "categories": goods + services,
            "capacity": cap, "rating": rating, "seeded": True,
        })
        inserted += 1
    return inserted


# Public price ranges (USD). DEMO VALUES, not real market data. goods: per unit, services: per hour.
MARKET_RANGES = {
    "Steel & Metals": ("goods", "per unit", 80, 140), "Industrial Fasteners": ("goods", "per unit", 0.5, 2.5),
    "Electronics": ("goods", "per unit", 8, 45), "Packaging": ("goods", "per unit", 0.3, 1.8),
    "Industrial Machinery": ("goods", "per unit", 900, 6000), "Chemicals": ("goods", "per unit", 2, 12),
    "Plastics & Polymers": ("goods", "per unit", 1.2, 4.5), "Textiles": ("goods", "per unit", 3, 15),
    "Logistics & Freight": ("service", "per hour", 55, 110), "Warehousing": ("service", "per hour", 25, 60),
    "Software Development": ("service", "per hour", 70, 160), "IT Consulting": ("service", "per hour", 90, 220),
    "Facilities Maintenance": ("service", "per hour", 30, 70), "Cleaning Services": ("service", "per hour", 20, 45),
    "Engineering Services": ("service", "per hour", 85, 190), "Customs Brokerage": ("service", "per hour", 60, 120),
    "Marine Surveying": ("service", "per hour", 100, 200), "Design & Branding": ("service", "per hour", 60, 140),
}


def market_range(category, rtype):
    """Public range for a category, or None. Never depends on any request's private data."""
    r = MARKET_RANGES.get(category or "")
    if not r or r[0] != rtype:
        return None
    return {"category": category, "type": r[0], "unit": r[2 - 1], "low": r[2], "high": r[3],
            "source": "Sample data: demo price ranges, not real market prices"}
