from fastapi import FastAPI, APIRouter, HTTPException, Header, Response, Request, Depends
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, model_validator
from typing import List, Optional, Literal, Dict
import uuid
from datetime import datetime, timezone, timedelta
import asyncio
import resend
import stripe
from anthropic import AsyncAnthropic

import billing
from matching import match_suppliers
from seed import seed_suppliers, CITY_PRESETS, GOODS_CATEGORIES, SERVICE_CATEGORIES

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ.get('MONGO_URL', 'mongodb://localhost:27017')
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ.get('DB_NAME', 'operon')]

app = FastAPI()
api_router = APIRouter(prefix="/api")

ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY')
ANTHROPIC_MODEL = os.environ.get('ANTHROPIC_MODEL', 'claude-sonnet-5-5')
RESEND_API_KEY = os.environ.get('RESEND_API_KEY')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:3000')
COOKIE_SECURE = os.environ.get('COOKIE_SECURE', 'false').lower() == 'true'
resend.api_key = RESEND_API_KEY
billing.configure()

logger = logging.getLogger(__name__)


async def llm_text(system: str, prompt: str, max_tokens: int = 300) -> Optional[str]:
    """One Claude call via the official SDK. Returns None when no key or on failure."""
    if not ANTHROPIC_API_KEY:
        return None
    try:
        ai = AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
        msg = await ai.messages.create(
            model=ANTHROPIC_MODEL, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip() or None
    except Exception as e:
        logger.error(f"Claude call failed: {e}")
        return None


# ---------------------------------------------------------------- models
class User(BaseModel):
    user_id: str
    email: str
    name: str
    picture: Optional[str] = None
    role: str
    company_name: Optional[str] = None
    created_at: str
    plan: str = "free"
    subscription_status: str = "none"


class DemoLogin(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Literal['buyer', 'supplier', 'admin']


class SessionResponse(BaseModel):
    user: User
    session_token: str


class Offers(BaseModel):
    goods_categories: List[str] = []
    service_categories: List[str] = []


class SupplierProfile(BaseModel):
    user_id: str
    offers: Offers = Offers()
    categories: List[str] = []
    location: str = ""
    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None
    rating: float = 0.0
    capacity: int = 0
    company_name: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class SupplierProfileCreate(BaseModel):
    offers: Offers
    city: str
    region: Optional[str] = None
    country: str
    capacity: int = Field(ge=0)
    company_name: Optional[str] = None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Reach(BaseModel):
    type: Literal['radius', 'city', 'region', 'country', 'countries', 'global']
    radius_km: Optional[float] = Field(default=None, gt=0)
    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None
    countries: Optional[List[str]] = None

    @model_validator(mode='after')
    def _complete(self):
        need = {'radius': self.radius_km, 'city': self.city, 'region': self.region,
                'country': self.country, 'countries': self.countries}
        if self.type != 'global' and not need[self.type]:
            raise ValueError(f"reach.type={self.type} requires its value")
        return self


class Contract(BaseModel):
    contract_id: str
    buyer_id: str
    buyer_name: str
    product: str
    type: Literal['goods', 'service'] = 'goods'
    category: Optional[str] = None
    scope: str = ""
    quantity_or_hours: float
    target_price: float
    location: str
    timeline: str
    reach: Reach = Reach(type='global')
    buyer_latitude: Optional[float] = None
    buyer_longitude: Optional[float] = None
    buyer_city: Optional[str] = None
    buyer_region: Optional[str] = None
    buyer_country: Optional[str] = None
    status: str
    ai_summary: Optional[str] = None
    created_at: str


class ContractCreate(BaseModel):
    product: str = Field(min_length=1)
    type: Literal['goods', 'service']
    category: Optional[str] = None
    scope: str = Field(min_length=1, description="Specs (goods) or scope of work (service)")
    quantity_or_hours: float = Field(gt=0)
    target_price: float = Field(gt=0)
    timeline: str
    location: str
    reach: Reach
    buyer_latitude: float = Field(ge=-90, le=90)
    buyer_longitude: float = Field(ge=-180, le=180)
    buyer_city: Optional[str] = None
    buyer_region: Optional[str] = None
    buyer_country: Optional[str] = None


class Bid(BaseModel):
    bid_id: str
    contract_id: str
    supplier_id: str
    supplier_name: str
    amount: float
    timeline: str
    notes: str
    status: str
    simulated: bool = False
    valid: bool = False
    created_at: str


class BidCreate(BaseModel):
    contract_id: str
    amount: float = Field(gt=0)
    timeline: str
    notes: str


class Match(BaseModel):
    match_id: str
    contract_id: str
    supplier_id: str
    supplier_name: str
    score: float
    distance_km: Optional[float] = None
    ai_recommendation: str
    status: str
    created_at: str


class NotificationPreference(BaseModel):
    user_id: str
    mode: Literal['real-time', 'batch']


class NotificationPreferenceUpdate(BaseModel):
    mode: Literal['real-time', 'batch']


class MatchUpdate(BaseModel):
    status: Literal['validated', 'rejected']
    admin_notes: Optional[str] = None


class ContractReroute(BaseModel):
    supplier_ids: List[str]
    reason: str


class ThemeUpdate(BaseModel):
    theme: Literal['light', 'dark']


class ContractStats(BaseModel):
    total_contracts: int
    active_bidding: int
    completed_contracts: int
    contract_activity: List[Dict]
    bid_trends: List[Dict]


# ---------------------------------------------------------------- auth
async def current_user(request: Request, authorization: Optional[str] = Header(None)) -> User:
    token = request.cookies.get("session_token") or (authorization.replace('Bearer ', '') if authorization else None)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session_doc = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not session_doc:
        raise HTTPException(status_code=401, detail="Invalid session")
    expires_at = datetime.fromisoformat(session_doc["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Session expired")
    user_doc = await db.users.find_one({"user_id": session_doc["user_id"]}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    return User(**user_doc)


@api_router.post("/auth/demo-login", response_model=SessionResponse)
async def demo_login(body: DemoLogin, response: Response):
    """Demo only: no password. Anyone can sign in as any email. Do not use in production."""
    email = body.email.strip().lower()
    user_doc = await db.users.find_one({"email": email}, {"_id": 0})
    if user_doc and user_doc.get("seeded"):
        raise HTTPException(status_code=403, detail="That email belongs to seed data")
    if user_doc:
        user_id = user_doc["user_id"]
        await db.users.update_one({"user_id": user_id}, {"$set": {"name": body.name, "role": body.role}})
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one({
            "user_id": user_id, "email": email, "name": body.name, "picture": None,
            "role": body.role, "company_name": None, "plan": "free",
            "subscription_status": "none",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    token = f"session_{uuid.uuid4().hex}"
    await db.user_sessions.insert_one({
        "user_id": user_id, "session_token": token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    response.set_cookie(key="session_token", value=token, httponly=True, secure=COOKIE_SECURE,
                        samesite="none" if COOKIE_SECURE else "lax", max_age=7 * 24 * 3600, path="/")
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    return {"user": User(**user_doc), "session_token": token}


@api_router.get("/auth/me", response_model=User)
async def get_current_user(user: User = Depends(current_user)):
    return user


@api_router.post("/auth/logout")
async def logout(request: Request, response: Response, authorization: Optional[str] = Header(None)):
    token = request.cookies.get("session_token") or (authorization.replace('Bearer ', '') if authorization else None)
    if token:
        await db.user_sessions.delete_one({"session_token": token})
    response.delete_cookie(key="session_token", path="/")
    return {"message": "Logged out successfully"}


@api_router.put("/auth/role")
async def update_user_role(role: Literal['buyer', 'supplier', 'admin'], user: User = Depends(current_user)):
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"role": role}})
    return {"message": "Role updated successfully"}


@api_router.put("/auth/profile")
async def update_user_profile(company_name: str, user: User = Depends(current_user)):
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"company_name": company_name}})
    return {"message": "Profile updated successfully"}


@api_router.get("/reference/options")
async def reference_options():
    """Categories and city presets for the forms."""
    return {
        "goods_categories": GOODS_CATEGORIES,
        "service_categories": SERVICE_CATEGORIES,
        "cities": [{"city": c, "region": r, "country": co, "latitude": la, "longitude": lo}
                   for c, r, co, la, lo in CITY_PRESETS],
    }


# ---------------------------------------------------------------- supplier profile
def _profile_doc(user_id: str, p: SupplierProfileCreate, rating: float = 0.0) -> dict:
    offers = p.offers.model_dump()
    return {
        "user_id": user_id, "offers": offers,
        "categories": offers["goods_categories"] + offers["service_categories"],
        "city": p.city, "region": p.region, "country": p.country,
        "location": f"{p.city}, {p.country}",
        "capacity": p.capacity, "company_name": p.company_name,
        "latitude": p.latitude, "longitude": p.longitude, "rating": rating,
    }


@api_router.post("/suppliers/profile", response_model=SupplierProfile)
async def create_supplier_profile(profile: SupplierProfileCreate, user: User = Depends(current_user)):
    if await db.supplier_profiles.find_one({"user_id": user.user_id}):
        raise HTTPException(status_code=400, detail="Supplier profile already exists")
    doc = _profile_doc(user.user_id, profile)
    await db.supplier_profiles.insert_one(dict(doc))
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"role": "supplier"}})
    return SupplierProfile(**doc)


@api_router.get("/suppliers/profile", response_model=SupplierProfile)
async def get_supplier_profile(user: User = Depends(current_user)):
    profile = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    if not profile:
        raise HTTPException(status_code=404, detail="Supplier profile not found")
    return SupplierProfile(**profile)


@api_router.put("/suppliers/profile", response_model=SupplierProfile)
async def update_supplier_profile(profile: SupplierProfileCreate, user: User = Depends(current_user)):
    existing = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Supplier profile not found")
    doc = _profile_doc(user.user_id, profile, existing.get("rating", 0.0))
    await db.supplier_profiles.update_one({"user_id": user.user_id}, {"$set": doc})
    return SupplierProfile(**doc)


# ---------------------------------------------------------------- requests (contracts)
async def run_matching(contract_id: str) -> List[dict]:
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        return []
    suppliers = await db.supplier_profiles.find({}, {"_id": 0}).to_list(5000)
    results = match_suppliers(contract, suppliers)[:10]
    created = []
    for r in results:
        s = r["supplier"]
        u = await db.users.find_one({"user_id": s["user_id"]}, {"_id": 0})
        match_doc = {
            "match_id": f"match_{uuid.uuid4().hex[:12]}",
            "contract_id": contract_id, "supplier_id": s["user_id"],
            "supplier_name": (u or {}).get("name") or s.get("company_name") or "Unknown",
            "score": r["score"], "distance_km": r["distance_km"],
            "score_breakdown": r["breakdown"],
            "ai_recommendation": f"Rule-based: {r['reasons']}",
            "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.matches.insert_one(dict(match_doc))
        await db.vendor_invitations.insert_one({
            "invitation_id": f"invite_{uuid.uuid4().hex[:12]}", "vendor_id": s["user_id"],
            "contract_id": contract_id, "invited_by": contract["buyer_id"],
            "message": f"Invitation for {contract['product']}", "status": "sent",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        created.append(match_doc)
        asyncio.create_task(notify_new_match(s["user_id"], contract_id))
    await db.contracts.update_one({"contract_id": contract_id},
                                  {"$set": {"status": "matched" if created else "posted"}})
    if created:
        asyncio.create_task(summarize_matches(contract_id, contract, created))
    return created


async def summarize_matches(contract_id: str, contract: dict, matches: List[dict]):
    lines = "\n".join(f"- {m['supplier_name']} score {m['score']} ({m['ai_recommendation']})" for m in matches[:5])
    text = await llm_text(
        "You are a procurement analyst. Be concise and factual. Use only the data given.",
        f"Request: {contract['product']} ({contract['type']}), scope: {contract['scope']}, "
        f"quantity/hours: {contract['quantity_or_hours']}, target price USD {contract['target_price']}.\n"
        f"Matched suppliers (already filtered by reach):\n{lines}\n"
        "In 2 sentences, say which supplier looks strongest and why.")
    if text:
        await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"ai_summary": text}})


async def create_request(contract: ContractCreate, user: User) -> dict:
    doc = {
        "contract_id": f"contract_{uuid.uuid4().hex[:12]}",
        "buyer_id": user.user_id, "buyer_name": user.name,
        **contract.model_dump(),
        "status": "posted", "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.contracts.insert_one(dict(doc))
    await log_activity("contract_created", user.user_id, {
        "contract_id": doc["contract_id"], "product": doc["product"], "target_price": doc["target_price"]})
    await run_matching(doc["contract_id"])
    try:
        await billing.meter(db, "request", user.user_id, doc["contract_id"])
    except Exception as e:  # billing must never block posting a request
        logger.error(f"Request meter failed: {e}")
    return await db.contracts.find_one({"contract_id": doc["contract_id"]}, {"_id": 0})


@api_router.post("/contracts", response_model=Contract)
@api_router.post("/requests", response_model=Contract)
async def create_contract(contract: ContractCreate, user: User = Depends(current_user)):
    if user.role not in ("buyer", "admin"):
        raise HTTPException(status_code=403, detail="Only buyers can post requests")
    return Contract(**await create_request(contract, user))


@api_router.get("/contracts", response_model=List[Contract])
@api_router.get("/requests", response_model=List[Contract])
async def get_contracts(user: User = Depends(current_user)):
    q = {"buyer_id": user.user_id} if user.role == "buyer" else {}
    return [Contract(**c) for c in await db.contracts.find(q, {"_id": 0}).to_list(1000)]


def _last7(items: List[dict]) -> Dict[str, int]:
    now = datetime.now(timezone.utc)
    buckets = {(now - timedelta(days=i)).strftime("%b %d"): 0 for i in range(6, -1, -1)}
    for it in items:
        d = datetime.fromisoformat(it["created_at"])
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        k = d.strftime("%b %d")
        if (now - d).days <= 6 and k in buckets:
            buckets[k] += 1
    return buckets


@api_router.get("/contracts/stats", response_model=ContractStats)
async def get_contract_stats(user: User = Depends(current_user)):
    q = {"buyer_id": user.user_id} if user.role == "buyer" else {}
    contracts = await db.contracts.find(q, {"_id": 0}).to_list(1000)
    bids = await db.bids.find({}, {"_id": 0}).to_list(1000)
    return {
        "total_contracts": len(contracts),
        "active_bidding": len([c for c in contracts if c["status"] in ["bidding", "matched"]]),
        "completed_contracts": len([c for c in contracts if c["status"] == "completed"]),
        "contract_activity": [{"date": k, "contracts": v} for k, v in _last7(contracts).items()],
        "bid_trends": [{"date": k, "bids": v} for k, v in _last7(bids).items()],
    }


async def _get_owned_contract(contract_id: str, user: User) -> dict:
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    if user.role == "buyer" and contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    return contract


@api_router.get("/contracts/{contract_id}", response_model=Contract)
async def get_contract(contract_id: str, user: User = Depends(current_user)):
    return Contract(**await _get_owned_contract(contract_id, user))


@api_router.put("/contracts/{contract_id}/status")
async def update_contract_status(contract_id: str, status: Literal['posted', 'matched', 'bidding', 'awarded', 'completed'],
                                 user: User = Depends(current_user)):
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    if user.role != "admin" and contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"status": status}})
    return {"message": "Contract status updated"}


# ---------------------------------------------------------------- bids
@api_router.post("/bids", response_model=Bid)
async def create_bid(bid: BidCreate, user: User = Depends(current_user)):
    if user.role != "supplier":
        raise HTTPException(status_code=403, detail="Only suppliers can bid")
    contract = await db.contracts.find_one({"contract_id": bid.contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    # A "valid quote": from a supplier matched to this request, amount > 0 (model-enforced),
    # first quote from that supplier, request still open, and not simulated.
    if not await db.matches.find_one({"contract_id": bid.contract_id, "supplier_id": user.user_id}):
        raise HTTPException(status_code=403, detail="You were not matched to this request")
    if await db.bids.find_one({"contract_id": bid.contract_id, "supplier_id": user.user_id}):
        raise HTTPException(status_code=409, detail="You already quoted on this request")
    if contract["status"] in ("awarded", "completed"):
        raise HTTPException(status_code=409, detail="Request is closed")
    bid_doc = {
        "bid_id": f"bid_{uuid.uuid4().hex[:12]}", "contract_id": bid.contract_id,
        "supplier_id": user.user_id, "supplier_name": user.name, "amount": bid.amount,
        "timeline": bid.timeline, "notes": bid.notes, "status": "submitted", "simulated": False, "valid": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.bids.insert_one(dict(bid_doc))
    try:
        await billing.meter(db, "quote", contract["buyer_id"], bid_doc["bid_id"])
    except Exception as e:
        logger.error(f"Quote meter failed: {e}")
    await log_activity("bid_submitted", user.user_id, {
        "bid_id": bid_doc["bid_id"], "contract_id": bid.contract_id, "amount": bid.amount})
    if contract["status"] in ("matched", "posted"):
        await db.contracts.update_one({"contract_id": bid.contract_id}, {"$set": {"status": "bidding"}})
    asyncio.create_task(notify_new_bid(contract["buyer_id"], bid_doc["bid_id"]))
    return Bid(**bid_doc)


@api_router.get("/bids", response_model=List[Bid])
async def get_bids(contract_id: Optional[str] = None, user: User = Depends(current_user)):
    if contract_id:
        await _get_owned_contract(contract_id, user)
        bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    elif user.role == "supplier":
        bids = await db.bids.find({"supplier_id": user.user_id}, {"_id": 0}).to_list(1000)
    else:
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
        bids = await db.bids.find({"contract_id": {"$in": [c["contract_id"] for c in contracts]}}, {"_id": 0}).to_list(1000)
    return [Bid(**b) for b in bids]


async def _score_bids(contract: dict, bids: List[dict]) -> List[dict]:
    scored = []
    for bid in bids:
        score = 0.0
        if bid["amount"] <= contract["target_price"]:
            score += (1 - bid["amount"] / contract["target_price"]) * 50
        supplier = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if supplier:
            score += supplier.get("rating", 0) * 10
        scored.append({**bid, "score": round(score, 2)})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


@api_router.get("/bids/ai-recommendations/{contract_id}")
async def get_bid_recommendations(contract_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    if not bids:
        return {"recommendations": [], "analysis": "No bids submitted yet", "best_match": None}
    scored = await _score_bids(contract, bids)
    bid_summary = "\n".join(
        f"Bid {i+1}: {b['supplier_name']}, USD {b['amount']}, {b['timeline']}, notes: {b['notes']}"
        f"{' (simulated)' if b.get('simulated') else ''}" for i, b in enumerate(bids))
    analysis = await llm_text(
        "You are an AI procurement analyst. Compare bids on price, timeline and supplier reputation. Use only the data given.",
        f"Request: {contract['product']} ({contract['type']}), target price USD {contract['target_price']}, "
        f"timeline {contract['timeline']}.\n\nBids:\n{bid_summary}\n\nGive a 2-3 sentence recommendation.")
    return {"recommendations": scored,
            "analysis": analysis or "AI analysis unavailable (no ANTHROPIC_API_KEY or call failed). Ranking is rule-based.",
            "best_match": scored[0]}


@api_router.get("/contracts/{contract_id}/supplier-locations")
async def get_supplier_locations(contract_id: str, user: User = Depends(current_user)):
    await _get_owned_contract(contract_id, user)
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    locations = []
    for bid in bids:
        sp = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if sp and sp.get("latitude") is not None and sp.get("longitude") is not None:
            locations.append({"supplier_name": bid["supplier_name"], "latitude": sp["latitude"],
                              "longitude": sp["longitude"], "location": sp["location"],
                              "bid_amount": bid["amount"]})
    return {"locations": locations}


# ---------------------------------------------------------------- matches
@api_router.get("/matches", response_model=List[Match])
async def get_matches(contract_id: Optional[str] = None, user: User = Depends(current_user)):
    if user.role == "supplier":
        q = {"supplier_id": user.user_id}
    elif user.role == "admin":
        q = {}
    else:
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
        q = {"contract_id": {"$in": [c["contract_id"] for c in contracts]}}
    if contract_id:
        q = {"$and": [q, {"contract_id": contract_id}]}
    return [Match(**m) for m in await db.matches.find(q, {"_id": 0}).to_list(1000)]


@api_router.put("/matches/{match_id}", response_model=Match)
async def update_match(match_id: str, update: MatchUpdate, user: User = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can validate matches")
    match = await db.matches.find_one({"match_id": match_id}, {"_id": 0})
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")
    await db.matches.update_one({"match_id": match_id}, {"$set": {"status": update.status, "admin_notes": update.admin_notes}})
    if update.status == "validated":
        await db.contracts.update_one({"contract_id": match["contract_id"]}, {"$set": {"status": "matched"}})
    return Match(**(await db.matches.find_one({"match_id": match_id}, {"_id": 0})))


@api_router.post("/contracts/{contract_id}/reroute")
async def reroute_contract(contract_id: str, reroute: ContractReroute, user: User = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can reroute contracts")
    if not await db.contracts.find_one({"contract_id": contract_id}):
        raise HTTPException(status_code=404, detail="Contract not found")
    for supplier_id in reroute.supplier_ids:
        sup = await db.users.find_one({"user_id": supplier_id}, {"_id": 0})
        await db.matches.insert_one({
            "match_id": f"match_{uuid.uuid4().hex[:12]}", "contract_id": contract_id,
            "supplier_id": supplier_id, "supplier_name": sup["name"] if sup else "Unknown",
            "score": 0, "ai_recommendation": f"Manual reroute by admin: {reroute.reason}",
            "status": "pending", "created_at": datetime.now(timezone.utc).isoformat()})
        asyncio.create_task(notify_new_match(supplier_id, contract_id))
    return {"message": f"Contract rerouted to {len(reroute.supplier_ids)} suppliers"}


# ---------------------------------------------------------------- preferences
@api_router.get("/notifications/preferences", response_model=NotificationPreference)
async def get_notification_preferences(user: User = Depends(current_user)):
    pref = await db.notification_preferences.find_one({"user_id": user.user_id}, {"_id": 0})
    if not pref:
        pref = {"user_id": user.user_id, "mode": "real-time"}
        await db.notification_preferences.insert_one(dict(pref))
    return NotificationPreference(**pref)


@api_router.put("/notifications/preferences")
async def update_notification_preferences(update: NotificationPreferenceUpdate, user: User = Depends(current_user)):
    await db.notification_preferences.update_one({"user_id": user.user_id}, {"$set": {"mode": update.mode}}, upsert=True)
    return {"message": "Notification preferences updated"}


@api_router.get("/theme/preferences")
async def get_theme_preferences(user: User = Depends(current_user)):
    pref = await db.theme_preferences.find_one({"user_id": user.user_id}, {"_id": 0})
    return pref or {"user_id": user.user_id, "theme": "light"}


@api_router.put("/theme/preferences")
async def update_theme_preferences(update: ThemeUpdate, user: User = Depends(current_user)):
    await db.theme_preferences.update_one({"user_id": user.user_id}, {"$set": {"theme": update.theme}}, upsert=True)
    return {"message": "Theme preference updated", "theme": update.theme}


# ---------------------------------------------------------------- simulation (clearly labelled)
@api_router.post("/simulate/bid/{contract_id}")
async def simulate_bid_submission(contract_id: str, vendor_index: int = 0, user: User = Depends(current_user)):
    """'Simulated supplier' button: a matched supplier bids. Bid is flagged simulated=True."""
    contract = await _get_owned_contract(contract_id, user)
    matches = await db.matches.find({"contract_id": contract_id}, {"_id": 0}).sort("score", -1).to_list(50)
    if vendor_index < 0 or vendor_index >= len(matches):
        raise HTTPException(status_code=404, detail="No matched supplier at this index")
    match = matches[vendor_index]
    existing = await db.bids.find_one({"contract_id": contract_id, "supplier_id": match["supplier_id"]}, {"_id": 0})
    if existing:
        return {"message": "Bid already submitted", "bid": existing}
    bid_doc = {
        "bid_id": f"bid_{uuid.uuid4().hex[:12]}", "contract_id": contract_id,
        "supplier_id": match["supplier_id"], "supplier_name": match["supplier_name"],
        "amount": round(contract["target_price"] * (0.9 + 0.04 * vendor_index), 2),
        "timeline": contract["timeline"], "notes": "Simulated supplier bid (demo data, not a real offer)",
        "status": "submitted", "simulated": True, "valid": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.bids.insert_one(dict(bid_doc))
    await db.matches.update_one({"match_id": match["match_id"]}, {"$set": {"status": "bid_submitted"}})
    if contract["status"] in ("posted", "matched"):
        await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"status": "bidding"}})
    await log_activity("bid_submitted", match["supplier_id"], {
        "bid_id": bid_doc["bid_id"], "contract_id": contract_id, "amount": bid_doc["amount"],
        "vendor_name": match["supplier_name"], "simulated": True})
    return {"message": "Simulated bid submitted", "bid": bid_doc}


@api_router.post("/contracts/{contract_id}/select-vendor")
async def select_vendor(contract_id: str, bid_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    bid = await db.bids.find_one({"bid_id": bid_id, "contract_id": contract_id}, {"_id": 0})
    if not bid:
        raise HTTPException(status_code=404, detail="Bid not found")
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {
        "status": "completed", "selected_bid_id": bid_id,
        "selected_vendor": bid["supplier_name"], "final_amount": bid["amount"]}})
    await db.bids.update_one({"bid_id": bid_id}, {"$set": {"status": "awarded"}})
    await log_activity("contract_completed", user.user_id, {
        "contract_id": contract_id, "vendor_name": bid["supplier_name"], "amount": bid["amount"]})
    return {"message": "Contract successfully fulfilled", "vendor": bid["supplier_name"], "amount": bid["amount"]}


# ---------------------------------------------------------------- activity / metrics / map
async def log_activity(event_type: str, user_id: str, details: dict):
    try:
        await db.activity_feed.insert_one({
            "activity_id": f"activity_{uuid.uuid4().hex[:12]}", "event_type": event_type,
            "user_id": user_id, "details": details, "timestamp": datetime.now(timezone.utc).isoformat()})
    except Exception as e:
        logger.error(f"Activity logging failed: {e}")


@api_router.get("/metrics/live")
async def get_live_metrics(user: User = Depends(current_user)):
    total_invites = await db.vendor_invitations.count_documents({})
    total_bids = await db.bids.count_documents({})
    bids = await db.bids.find({}, {"_id": 0}).to_list(1000)
    contracts = await db.contracts.find({}, {"_id": 0}).to_list(1000)
    avg_bid = sum(b["amount"] for b in bids) / len(bids) if bids else 0
    avg_target = sum(c["target_price"] for c in contracts) / len(contracts) if contracts else 0
    return {
        "total_invites": total_invites, "total_bids": total_bids,
        "response_rate": round(total_bids / total_invites * 100, 1) if total_invites else 0,
        "avg_bid_price": round(avg_bid, 2), "avg_target_price": round(avg_target, 2),
        "invited_vendors": await db.vendor_invitations.count_documents({"status": "sent"}),
        "active_bids": await db.bids.count_documents({"status": "submitted"}),
    }


@api_router.get("/activity/feed")
async def get_activity_feed(limit: int = 20, user: User = Depends(current_user)):
    acts = await db.activity_feed.find({}, {"_id": 0}).sort("timestamp", -1).limit(limit).to_list(limit)
    return {"activities": acts}


@api_router.get("/ai/best-supplier/{contract_id}")
async def get_best_supplier(contract_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    if not bids:
        return {"best_supplier": None, "score": 0, "reason": "No bids received yet"}
    scored = await _score_bids(contract, bids)
    best = scored[0]
    reasons = []
    if best["amount"] <= contract["target_price"]:
        reasons.append(f"At or under target (${best['amount']:,.0f})")
    sp = await db.supplier_profiles.find_one({"user_id": best["supplier_id"]}, {"_id": 0})
    if sp and sp.get("rating", 0) > 4:
        reasons.append(f"High rating ({sp['rating']}/5)")
    best["reason"] = ", ".join(reasons)
    return {"best_supplier": best, "score": best["score"], "reason": best["reason"]}


@api_router.get("/map/vendors")
async def get_map_vendors(contract_id: Optional[str] = None, user: User = Depends(current_user)):
    """Suppliers on the map. With contract_id, only that request's matched suppliers."""
    if contract_id:
        await _get_owned_contract(contract_id, user)
        ids = [m["supplier_id"] for m in await db.matches.find({"contract_id": contract_id}, {"_id": 0}).to_list(100)]
        suppliers = await db.supplier_profiles.find({"user_id": {"$in": ids}}, {"_id": 0}).to_list(1000)
    else:
        suppliers = await db.supplier_profiles.find({}, {"_id": 0}).to_list(1000)
    out = []
    for s in suppliers:
        if s.get("latitude") is None or s.get("longitude") is None:
            continue
        u = await db.users.find_one({"user_id": s["user_id"]}, {"_id": 0})
        bid_q = {"supplier_id": s["user_id"], **({"contract_id": contract_id} if contract_id else {})}
        bid_count = await db.bids.count_documents(bid_q)
        invited = await db.vendor_invitations.count_documents(
            {"vendor_id": s["user_id"], **({"contract_id": contract_id} if contract_id else {})})
        status, color = ("bid_submitted", "green") if bid_count else (("invited", "yellow") if invited else ("none", "blue"))
        out.append({"user_id": s["user_id"], "name": (u or {}).get("name", "Unknown"),
                    "latitude": s["latitude"], "longitude": s["longitude"], "location": s.get("location", ""),
                    "status": status, "color": color, "bid_count": bid_count,
                    "company_name": s.get("company_name", ""), "rating": s.get("rating", 0),
                    "offers": s.get("offers")})
    return {"vendors": out}


# ---------------------------------------------------------------- billing
@api_router.post("/billing/checkout")
async def billing_checkout(user: User = Depends(current_user)):
    if user.role != "buyer":
        raise HTTPException(status_code=403, detail="Only buyers can subscribe")
    if not stripe.api_key:
        raise HTTPException(status_code=503, detail="Stripe is not configured (STRIPE_SECRET_KEY)")
    doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if doc.get("subscription_status") == "active":
        raise HTTPException(status_code=409, detail="Already subscribed")
    try:
        customer_id = doc.get("stripe_customer_id") or await asyncio.to_thread(billing.create_customer, doc)
        await db.users.update_one({"user_id": user.user_id}, {"$set": {"stripe_customer_id": customer_id}})
        prices = await asyncio.to_thread(billing.ensure_prices)
        session = await asyncio.to_thread(billing.create_checkout_session, doc, customer_id, prices, FRONTEND_URL)
    except stripe.StripeError as e:
        logger.error(f"Stripe checkout failed: {e}")
        raise HTTPException(status_code=502, detail="Stripe error creating checkout session")
    return {"url": session.url, "session_id": session.id}


@api_router.get("/billing/summary")
async def billing_summary(user: User = Depends(current_user)):
    """Plan, usage counts, Stripe credit balance and Stripe invoice preview.
    Credits and the preview are read live from Stripe; each part fails independently."""
    doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    out = {"plan": user.plan, "subscription_status": user.subscription_status,
           "unit_prices_cents": {"requests_posted": billing.REQUEST_PRICE_CENTS, "valid_quotes": billing.QUOTE_PRICE_CENTS},
           "credits": None, "credits_error": None, "invoice_preview": None, "invoice_preview_error": None}
    customer, sub = doc.get("stripe_customer_id"), doc.get("stripe_subscription_id")
    if stripe.api_key and customer:
        await billing.retry_failed(db, user.user_id)
    out["usage"] = await billing.usage_counts(db, user.user_id)
    if not (stripe.api_key and customer and sub):
        return out
    try:
        price_ids = await asyncio.to_thread(billing.usage_price_ids)
        out["credits"] = await asyncio.to_thread(billing.credit_balance, customer, price_ids)
    except Exception as e:
        out["credits_error"] = str(e)[:200]
    try:
        out["invoice_preview"] = await asyncio.to_thread(billing.invoice_preview, customer, sub)
    except Exception as e:
        out["invoice_preview_error"] = str(e)[:200]
    return out


@api_router.post("/contracts/{contract_id}/sla-check")
async def sla_check(contract_id: str, demo: bool = False, user: User = Depends(current_user)):
    """Evaluate the 7-day / 3-valid-quotes guarantee. demo=true skips the 7-day wait."""
    contract = await _get_owned_contract(contract_id, user)
    return await billing.check_sla(db, contract, force=demo)


@api_router.post("/billing/webhook")
async def billing_webhook(request: Request):
    payload = await request.body()  # raw bytes: signature is computed over these exactly
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(status_code=503, detail="STRIPE_WEBHOOK_SECRET not set")
    try:
        event = stripe.Webhook.construct_event(payload, request.headers.get("stripe-signature", ""), secret)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(status_code=400, detail="Invalid signature")
    if await db.stripe_events.find_one({"event_id": event["id"]}):
        return {"received": True, "duplicate": True}
    try:
        result = await billing.handle_event(db, event)
    except Exception as e:
        logger.exception("Webhook handler failed")
        raise HTTPException(status_code=500, detail="Handler error")  # Stripe will retry
    try:
        await db.stripe_events.insert_one({"event_id": event["id"], "type": event["type"],
                                           "result": result, "processed_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        pass  # a concurrent delivery stored it first; handlers are idempotent
    return {"received": True, "result": result}


# ---------------------------------------------------------------- notifications
async def _send_email(to: str, subject: str, html: str):
    if RESEND_API_KEY and RESEND_API_KEY != "re_your_api_key_here":
        await asyncio.to_thread(resend.Emails.send, {"from": SENDER_EMAIL, "to": [to], "subject": subject, "html": html})


async def notify_new_match(supplier_id: str, contract_id: str):
    try:
        supplier = await db.users.find_one({"user_id": supplier_id}, {"_id": 0})
        contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
        if not supplier or not contract or supplier.get("seeded"):
            return
        pref = await db.notification_preferences.find_one({"user_id": supplier_id}, {"_id": 0})
        if (pref["mode"] if pref else "real-time") != "real-time":
            return
        await _send_email(supplier["email"], "New request on Operon", (
            f"<h2>New request matched to your profile</h2><p>{supplier['name']}, a buyer posted: "
            f"<b>{contract['product']}</b> ({contract['type']}), quantity/hours {contract['quantity_or_hours']}, "
            f"target price USD {contract['target_price']}, timeline {contract['timeline']}. Log in to bid.</p>"))
    except Exception as e:
        logger.error(f"Notification failed: {e}")


async def notify_new_bid(buyer_id: str, bid_id: str):
    try:
        buyer = await db.users.find_one({"user_id": buyer_id}, {"_id": 0})
        bid = await db.bids.find_one({"bid_id": bid_id}, {"_id": 0})
        contract = await db.contracts.find_one({"contract_id": bid["contract_id"]}, {"_id": 0}) if bid else None
        if not buyer or not bid or not contract:
            return
        await _send_email(buyer["email"], f"New bid for {contract['product']}", (
            f"<h2>New bid</h2><p>{bid['supplier_name']} bid USD {bid['amount']} ({bid['timeline']}) "
            f"on {contract['product']}.</p>"))
    except Exception as e:
        logger.error(f"Notification failed: {e}")


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[o for o in os.environ.get('CORS_ORIGINS', FRONTEND_URL).split(',') if o],
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')


_sla_task = None


async def _sla_loop(interval: int):
    while True:
        try:
            n = await billing.sweep_sla(db)
            if n:
                logger.info(f"SLA sweep checked {n} requests")
        except Exception as e:
            logger.error(f"SLA sweep failed: {e}")
        await asyncio.sleep(interval)


@app.on_event("startup")
async def startup():
    await db.stripe_events.create_index("event_id", unique=True)
    await db.credit_ledger.create_index("event_id", unique=True)
    await db.usage_events.create_index("identifier", unique=True)
    await db.credit_notes.create_index("contract_id", unique=True)
    global _sla_task
    interval = int(os.environ.get("OPERON_SLA_SWEEP_SECONDS", "3600"))
    if interval > 0:
        _sla_task = asyncio.create_task(_sla_loop(interval))
    await db.users.create_index("email", unique=True)
    n = await seed_suppliers(db)
    if n:
        logger.info(f"Seeded {n} suppliers")


@app.on_event("shutdown")
async def shutdown_db_client():
    if _sla_task:
        _sla_task.cancel()
    client.close()
