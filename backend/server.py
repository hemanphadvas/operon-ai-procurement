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
import sealed
import ai_firewall
from pymongo.errors import DuplicateKeyError
from fastapi.responses import JSONResponse
import mailer
import outreach
from fastapi.responses import HTMLResponse
from html import escape as html_escape
from matching import match_suppliers, in_reach, category_score
from seed import seed_suppliers, CITY_PRESETS, GOODS_CATEGORIES, SERVICE_CATEGORIES, MARKET_RANGES, market_range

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
DEMO_MODE = os.environ.get('OPERON_DEMO_MODE', 'false').lower() == 'true'
# Production: no seed suppliers, no invented market ranges, simulation is admin-only and unmatched seed rows are ignored.
PRODUCTION = os.environ.get('OPERON_ENV', '').lower() == 'production'
COOKIE_SECURE = os.environ.get('COOKIE_SECURE', 'false').lower() == 'true'
resend.api_key = RESEND_API_KEY
billing.configure()

logger = logging.getLogger(__name__)


def ai_provider() -> Optional[str]:
    if (os.environ.get("GEMINI_API_KEY") or "").strip():
        return "gemini"
    return "claude" if (os.environ.get("ANTHROPIC_API_KEY") or ANTHROPIC_API_KEY or "").strip() else None


def _gemini_call(system: str, prompt: str, max_tokens: int) -> Optional[str]:
    import requests
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip(), "Content-Type": "application/json"},
                      json={"systemInstruction": {"parts": [{"text": system}]},
                            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                            "generationConfig": {"maxOutputTokens": max_tokens}}, timeout=45)
    r.raise_for_status()
    parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    return "".join(p.get("text", "") for p in parts).strip() or None


async def llm_complete(system: str, prompt: str, max_tokens: int = 300) -> tuple:
    """(text, source). source is "gemini", "claude" or None (no key, or the call failed: callers fall back to rules).
    Callers must pass prompts through the AI firewall first; nothing here inspects them."""
    prov = ai_provider()
    if prov == "gemini":
        try:
            text = await asyncio.to_thread(_gemini_call, system, prompt, max_tokens)
            return (text, "gemini") if text else (None, None)
        except Exception as e:
            logger.error(f"Gemini call failed: {type(e).__name__}")
            return None, None
    if prov == "claude":
        try:
            ai = AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY") or ANTHROPIC_API_KEY)
            msg = await ai.messages.create(
                model=os.environ.get("ANTHROPIC_MODEL", ANTHROPIC_MODEL), max_tokens=max_tokens, system=system,
                messages=[{"role": "user", "content": prompt}])
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
            return (text, "claude") if text else (None, None)
        except Exception as e:
            logger.error(f"Claude call failed: {e}")
    return None, None


async def llm_text(system: str, prompt: str, max_tokens: int = 300) -> Optional[str]:
    return (await llm_complete(system, prompt, max_tokens))[0]


def public_range(category, rtype):
    """Invented demo ranges exist only outside production."""
    return None if PRODUCTION else market_range(category, rtype)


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
    costs: Optional[Dict] = None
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
    unit_cost: Optional[float] = Field(default=None, ge=0)      # USD per unit (goods) or hour (service); private
    margin_pct: Optional[float] = Field(default=None, ge=0, le=1000)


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
    target_price: Optional[float] = None    # buyer's private budget: only returned to the buyer who set it
    close_at: str = ""
    closed_at: Optional[str] = None
    revealed_at: Optional[str] = None
    award_id: Optional[str] = None
    round: int = 1                           # 2 once the buyer opened the best-and-final round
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
    close_at: Optional[datetime] = None     # bids are sealed until then; default 7 days


class AwardCreate(BaseModel):
    bid_id: str
    po_number: str = Field(min_length=1, max_length=140)
    tax_id: str = Field(min_length=1, max_length=140)


class Bid(BaseModel):
    bid_id: str
    contract_id: str
    fingerprint: str
    status: str
    simulated: bool = False
    valid: bool = False
    sealed: bool = True
    round: int = 1
    created_at: str
    # Absent (None) until the request closes and bids are revealed
    supplier_id: Optional[str] = None
    supplier_name: Optional[str] = None
    amount: Optional[float] = None
    timeline: Optional[str] = None
    notes: Optional[str] = None
    salt: Optional[str] = None
    hash_verified: Optional[bool] = None
    supplier_seeded: Optional[bool] = None   # True = the bidder is a sample supplier


class RoundTwoCreate(BaseModel):
    close_at: datetime


class OutreachApprove(BaseModel):
    supplier_ids: List[str] = Field(min_length=1, max_length=50)


class InviteBid(BaseModel):
    amount: float = Field(gt=0, le=1_000_000_000)
    timeline: str = Field(max_length=200)
    notes: str = Field(default="", max_length=2000)


class BidCreate(BaseModel):
    contract_id: str
    amount: float = Field(gt=0, le=1_000_000_000)
    timeline: str = Field(max_length=200)
    notes: str = Field(default="", max_length=2000)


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
    seeded: bool = False          # True = sample supplier shipped with the app, not a real company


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
        "costs": {"unit_cost": p.unit_cost, "margin_pct": p.margin_pct},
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
    suppliers = await db.supplier_profiles.find({"seeded": {"$ne": True}} if PRODUCTION else {}, {"_id": 0}).to_list(5000)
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
    await db.contracts.update_one({"contract_id": contract_id},
                                  {"$set": {"status": "matched" if created else "posted"}})
    if created:
        asyncio.create_task(summarize_matches(contract_id, contract, created))
    return created


async def summarize_matches(contract_id: str, contract: dict, matches: List[dict]):
    # No target price here: the buyer's private budget never goes to an AI prompt.
    lines = "\n".join(f"- {m['supplier_name']} score {m['score']} ({m['ai_recommendation']})" for m in matches[:5])
    system = "You are a procurement analyst. Be concise and factual. Use only the data given."
    prompt = (f"Request: {contract['product']} ({contract['type']}), scope: {contract['scope']}, "
              f"quantity/hours: {contract['quantity_or_hours']}.\n"
              f"Matched suppliers (already filtered by reach):\n{lines}\n"
              "In 2 sentences, say which supplier looks strongest and why.")
    text = (await _firewalled_ai(contract, system, prompt))["ai_text"]
    if text:
        await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"ai_summary": text}})


async def create_request(contract: ContractCreate, user: User) -> dict:
    now = datetime.now(timezone.utc)
    close_at = contract.close_at or (now + timedelta(days=7))
    if close_at.tzinfo is None:
        close_at = close_at.replace(tzinfo=timezone.utc)
    if close_at <= now + timedelta(seconds=30) or close_at > now + timedelta(days=90):
        raise HTTPException(status_code=422, detail="close_at must be between 30 seconds and 90 days from now")
    data = contract.model_dump()
    data["close_at"] = close_at.isoformat()
    doc = {
        "contract_id": f"contract_{uuid.uuid4().hex[:12]}",
        "buyer_id": user.user_id, "buyer_name": user.name, **data,
        "status": "posted", "created_at": now.isoformat(),
        "closed_at": None, "revealed_at": None, "round": 1,
    }
    await db.contracts.insert_one(dict(doc))
    await sealed.append_event(db, doc["contract_id"], "request", {
        "title": doc["product"], "type": doc["type"], "category": doc["category"],
        "quantity_or_hours": doc["quantity_or_hours"], "reach_type": doc["reach"]["type"],
        "close_at": doc["close_at"], "buyer_id": user.user_id})
    await log_activity("contract_created", user.user_id, {"contract_id": doc["contract_id"], "product": doc["product"]})
    await run_matching(doc["contract_id"])
    try:
        await billing.meter(db, "request", user.user_id, doc["contract_id"])
    except Exception as e:  # billing must never block posting a request
        logger.error(f"Request meter failed: {e}")
    return await db.contracts.find_one({"contract_id": doc["contract_id"]}, {"_id": 0})


def contract_out(c: dict, user: User) -> dict:
    """The buyer's private budget and AI notes are only ever returned to the buyer who owns the request."""
    out = dict(c)
    if user.user_id != c["buyer_id"]:
        out["target_price"] = None
        out["ai_summary"] = None
    return out


@api_router.post("/contracts", response_model=Contract)
@api_router.post("/requests", response_model=Contract)
async def create_contract(contract: ContractCreate, user: User = Depends(current_user)):
    if user.role not in ("buyer", "admin"):
        raise HTTPException(status_code=403, detail="Only buyers can post requests")
    return Contract(**contract_out(await create_request(contract, user), user))


@api_router.get("/contracts", response_model=List[Contract])
@api_router.get("/requests", response_model=List[Contract])
async def get_contracts(user: User = Depends(current_user)):
    if user.role == "supplier":
        ids = [m["contract_id"] for m in await db.matches.find({"supplier_id": user.user_id}, {"_id": 0}).to_list(5000)]
        q = {"contract_id": {"$in": ids}}
    elif user.role == "buyer":
        q = {"buyer_id": user.user_id}
    else:
        q = {}
    out = []
    for c in await db.contracts.find(q, {"_id": 0}).to_list(1000):
        out.append(Contract(**contract_out(await sealed.ensure_closed(db, c), user)))
    return out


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
    q = {"buyer_id": user.user_id} if user.role == "buyer" else ({} if user.role == "admin" else {"contract_id": None})
    contracts = await db.contracts.find(q, {"_id": 0}).to_list(1000)
    ids = [c["contract_id"] for c in contracts]
    bids = await load_bids({"contract_id": {"$in": ids}})
    return {
        "total_contracts": len(contracts),
        "active_bidding": len([c for c in contracts if c["status"] in ["bidding", "matched"]]),
        "completed_contracts": len([c for c in contracts if c["status"] == "completed"]),
        "contract_activity": [{"date": k, "contracts": v} for k, v in _last7(contracts).items()],
        "bid_trends": [{"date": k, "bids": v} for k, v in _last7(bids).items()],
    }


async def _get_owned_contract(contract_id: str, user: User) -> dict:
    """Load a request the caller may see (owner, admin, or a supplier matched to it), closing it if its deadline passed."""
    c = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Contract not found")
    allowed = user.role == "admin" or c["buyer_id"] == user.user_id
    if not allowed and user.role == "supplier":
        allowed = bool(await db.matches.find_one({"contract_id": contract_id, "supplier_id": user.user_id}))
    if not allowed:
        raise HTTPException(status_code=403, detail="Not authorized")
    return await sealed.ensure_closed(db, c)


@api_router.get("/contracts/{contract_id}", response_model=Contract)
async def get_contract(contract_id: str, user: User = Depends(current_user)):
    return Contract(**contract_out(await _get_owned_contract(contract_id, user), user))


@api_router.put("/contracts/{contract_id}/status")
async def update_contract_status(contract_id: str, status: Literal['posted', 'matched', 'bidding', 'closed'],
                                 user: User = Depends(current_user)):
    """Manual status override. Awarding goes through /award; closing through /close."""
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    if user.role != "admin" and contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"status": status}})
    return {"message": "Contract status updated"}


@api_router.post("/contracts/{contract_id}/close")
async def close_now(contract_id: str, user: User = Depends(current_user)):
    """Buyer closes bidding now (demo shortcut for waiting until close_at). Reveals all bids."""
    c = await _get_owned_contract(contract_id, user)
    if c["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Only the buyer can close the request")
    if not sealed.is_revealed(c):
        await db.contracts.update_one({"contract_id": contract_id, "closed_at": None},
                                      {"$set": {"close_at": datetime.now(timezone.utc).isoformat()}})
        c = await sealed.close_request(db, contract_id, "buyer_closed")
    return {"closed_at": c["closed_at"], "revealed_at": c.get("revealed_at")}


# ---------------------------------------------------------------- bids (sealed until close)
async def load_bids(query: dict, *, sort: bool = True, include_sealed: bool = False) -> List[dict]:
    """The only reader of bid documents. Sealed fields are decrypted ONLY for revealed bids, so code that
    forgot to check the reveal state hits a KeyError instead of leaking. include_sealed is for the AI firewall."""
    cur = db.bids.find(query, {"_id": 0})
    if sort:
        cur = cur.sort("created_at", 1)
    out = []
    for b in await cur.to_list(5000):
        out.append(sealed.open_doc(b) if (include_sealed or b.get("revealed")) else b)
    return out


async def _seal_bid(contract: dict, supplier_id: str, supplier_name: str, amount: float, timeline: str,
                    notes: str, simulated: bool, valid: bool, created_at: str, via: str = "account") -> dict:
    cents = sealed.amount_to_cents(amount)
    salt = sealed.new_salt()
    bid_id = f"bid_{uuid.uuid4().hex[:12]}"
    try:
        blob = sealed.encrypt_fields(contract["contract_id"], bid_id, supplier_id, cents, timeline, notes, salt)
    except sealed.SealedKeyMissing as e:
        logger.error(f"Sealed bids are disabled: {e}")
        raise HTTPException(status_code=503, detail="Sealed bids are unavailable: encryption key is not configured on the server")
    # amount, timeline, notes and salt exist ONLY inside `enc` (AES-256-GCM, key from the environment).
    return {
        "bid_id": bid_id, "contract_id": contract["contract_id"], "round": contract.get("round", 1),
        "supplier_id": supplier_id, "supplier_name": supplier_name, "enc": blob,
        "fingerprint": sealed.bid_fingerprint(contract["contract_id"], supplier_id, cents, timeline, notes, salt),
        "status": "submitted", "simulated": simulated, "valid": valid, "revealed": False, "via": via,
        "created_at": created_at,
    }


async def _store_bid(contract: dict, doc: dict) -> dict:
    """Insert, log in the chain, and undo if the request closed while we were writing."""
    await db.bids.insert_one(dict(doc))
    cur = await db.contracts.find_one({"contract_id": contract["contract_id"]}, {"_id": 0})
    if cur.get("closed_at") and sealed.parse_dt(cur["closed_at"]) <= sealed.parse_dt(doc["created_at"]):
        await db.bids.delete_one({"bid_id": doc["bid_id"]})
        raise HTTPException(status_code=409, detail="Bidding is closed")
    await sealed.append_event(db, contract["contract_id"], "bid", {
        "bid_id": doc["bid_id"], "supplier_id": doc["supplier_id"], "fingerprint": doc["fingerprint"],
        "round": doc["round"], "via": doc.get("via", "account")})
    if cur["status"] in ("matched", "posted"):
        await db.contracts.update_one({"contract_id": contract["contract_id"]}, {"$set": {"status": "bidding"}})
    return doc


async def _submit_real_bid(contract: dict, supplier_id: str, supplier_name: str, amount: float, timeline: str,
                           notes: str, via: str) -> dict:
    """Shared by signed-in suppliers and one-time invite links. Contract must already be ensure_closed()."""
    if sealed.is_closed(contract) or contract["status"] in ("closed", "awarded", "completed"):
        raise HTTPException(status_code=409, detail="Bidding is closed for this request")
    rnd = contract.get("round", 1)
    if rnd > 1 and not await db.bids.find_one({"contract_id": contract["contract_id"], "supplier_id": supplier_id, "round": 1}):
        raise HTTPException(status_code=403, detail="Only suppliers who bid in round 1 may bid in the best-and-final round")
    if await db.bids.find_one({"contract_id": contract["contract_id"], "supplier_id": supplier_id, "round": rnd}):
        raise HTTPException(status_code=409, detail="You already quoted in this round")
    # A "valid quote": matched supplier, amount > 0 (model-enforced), first quote of the round, open, not simulated.
    doc = await _seal_bid(contract, supplier_id, supplier_name, amount, timeline, notes,
                          simulated=False, valid=True, created_at=datetime.now(timezone.utc).isoformat(), via=via)
    await _store_bid(contract, doc)
    try:
        await billing.meter(db, "quote", contract["buyer_id"], doc["bid_id"])
    except Exception as e:
        logger.error(f"Quote meter failed: {e}")
    await log_activity("bid_submitted", supplier_id, {
        "bid_id": doc["bid_id"], "contract_id": contract["contract_id"], "fingerprint": doc["fingerprint"], "round": rnd})
    asyncio.create_task(notify_new_bid(contract["buyer_id"], doc["bid_id"]))
    return doc


@api_router.post("/bids", response_model=Bid)
async def create_bid(bid: BidCreate, user: User = Depends(current_user)):
    if user.role != "supplier":
        raise HTTPException(status_code=403, detail="Only suppliers can bid")
    contract = await db.contracts.find_one({"contract_id": bid.contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    contract = await sealed.ensure_closed(db, contract)
    if not await db.matches.find_one({"contract_id": bid.contract_id, "supplier_id": user.user_id}):
        raise HTTPException(status_code=403, detail="You were not matched to this request")
    doc = await _submit_real_bid(contract, user.user_id, user.name, bid.amount, bid.timeline, bid.notes, via="account")
    return Bid(**sealed.bid_view(doc, contract, user.user_id, user.role))


@api_router.get("/bids", response_model=List[Bid])
async def get_bids(contract_id: Optional[str] = None, user: User = Depends(current_user)):
    out = []
    if contract_id:
        contract = await _get_owned_contract(contract_id, user)
        for b in await load_bids({"contract_id": contract_id}):
            out.append(sealed.bid_view(b, contract, user.user_id, user.role))
    else:
        if user.role == "supplier":
            bids = await load_bids({"supplier_id": user.user_id})
        else:
            ids = [c["contract_id"] for c in await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)]
            bids = await load_bids({"contract_id": {"$in": ids}})
        cache = {}
        for b in bids:
            if b["contract_id"] not in cache:
                c = await db.contracts.find_one({"contract_id": b["contract_id"]}, {"_id": 0})
                cache[b["contract_id"]] = await sealed.ensure_closed(db, c)
            out.append(sealed.bid_view(b, cache[b["contract_id"]], user.user_id, user.role))
    seeded = await _seeded_ids([o["supplier_id"] for o in out if o.get("supplier_id")])
    for o in out:
        if o.get("supplier_id"):
            o["supplier_seeded"] = o["supplier_id"] in seeded
    return [Bid(**o) for o in out]


async def _score_bids(contract: dict, bids: List[dict]) -> List[dict]:
    """Only called with revealed bids."""
    scored = []
    for bid in bids:
        amount = bid["amount_cents"] / 100
        score = 0.0
        if amount <= contract["target_price"]:
            score += (1 - amount / contract["target_price"]) * 50
        supplier = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if supplier:
            score += supplier.get("rating", 0) * 10
        scored.append({**sealed.bid_view(bid, contract, contract["buyer_id"], "buyer"), "score": round(score, 2)})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


@api_router.get("/bids/ai-recommendations/{contract_id}")
async def get_bid_recommendations(contract_id: str, user: User = Depends(current_user)):
    """Post-close analysis of REVEALED bids. Not one of the two firewalled suggestion features."""
    contract = await _get_owned_contract(contract_id, user)
    if contract["buyer_id"] != user.user_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Not authorized")
    if not sealed.is_revealed(contract):
        return {"sealed": True, "recommendations": [], "best_match": None,
                "analysis": f"Bids are sealed until {contract['close_at']}"}
    bids = await load_bids({"contract_id": contract_id})
    if not bids:
        return {"sealed": False, "recommendations": [], "analysis": "No bids submitted", "best_match": None}
    scored = await _score_bids(contract, bids)
    bid_summary = "\n".join(f"Bid {i+1}: {b['supplier_name']}, USD {b['amount']}, {b['timeline']}, notes: {b['notes']}"
                            f"{' (simulated)' if b['simulated'] else ''}" for i, b in enumerate(scored))
    analysis = await llm_text(
        "You are an AI procurement analyst. Compare bids on price, timeline and supplier reputation. Use only the data given.",
        f"Request: {contract['product']} ({contract['type']}), timeline {contract['timeline']}.\n\n"
        f"Revealed bids:\n{bid_summary}\n\nGive a 2-3 sentence recommendation.")
    return {"sealed": False, "recommendations": scored,
            "analysis": analysis or "AI analysis unavailable (no GEMINI_API_KEY or ANTHROPIC_API_KEY, or the call failed). Ranking is rule-based.",
            "best_match": scored[0]}


@api_router.get("/contracts/{contract_id}/supplier-locations")
async def get_supplier_locations(contract_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    if not sealed.is_revealed(contract) or user.role == "supplier":
        return {"locations": []}
    locations = []
    for bid in await load_bids({"contract_id": contract_id}):
        sp = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if sp and sp.get("latitude") is not None and sp.get("longitude") is not None:
            locations.append({"supplier_name": bid["supplier_name"], "latitude": sp["latitude"],
                              "longitude": sp["longitude"], "location": sp["location"],
                              "bid_amount": bid["amount_cents"] / 100})
    return {"locations": locations}


# ---------------------------------------------------------------- matches
async def _seeded_ids(ids: List[str]) -> set:
    """Which of these suppliers are SAMPLE DATA (seed suppliers), not real companies."""
    return {p["user_id"] async for p in db.supplier_profiles.find({"user_id": {"$in": list(ids)}, "seeded": True}, {"_id": 0, "user_id": 1})}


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
    rows = await db.matches.find(q, {"_id": 0}).to_list(1000)
    seeded = await _seeded_ids([m["supplier_id"] for m in rows])
    return [Match(**{**m, "seeded": m["supplier_id"] in seeded}) for m in rows]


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
    """'Simulated supplier' button: a matched supplier submits a SEALED bid, flagged simulated=True.
    Same hashing and chain path as a real bid; never metered, never a valid quote."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Simulated suppliers are admin-only")
    contract = await _get_owned_contract(contract_id, user)
    if sealed.is_closed(contract):
        raise HTTPException(status_code=409, detail="Bidding is closed for this request")
    matches = await db.matches.find({"contract_id": contract_id}, {"_id": 0}).sort("score", -1).to_list(50)
    if vendor_index < 0 or vendor_index >= len(matches):
        raise HTTPException(status_code=404, detail="No matched supplier at this index")
    match = matches[vendor_index]
    if contract.get("round", 1) > 1 and not await db.bids.find_one(
            {"contract_id": contract_id, "supplier_id": match["supplier_id"], "round": 1}):
        raise HTTPException(status_code=409, detail="Only round-1 bidders can take part in the best-and-final round")
    existing = await db.bids.find_one({"contract_id": contract_id, "supplier_id": match["supplier_id"],
                                       "round": contract.get("round", 1)}, {"_id": 0})
    if existing:
        return {"message": "Bid already submitted", "bid": sealed.bid_view(existing, contract, user.user_id, user.role)}
    doc = await _seal_bid(
        contract, match["supplier_id"], match["supplier_name"],
        round(contract["target_price"] * (0.9 + 0.04 * vendor_index), 2), contract["timeline"],
        "Simulated supplier bid (demo data, not a real offer)", simulated=True, valid=False,
        created_at=datetime.now(timezone.utc).isoformat(), via="simulated")
    await _store_bid(contract, doc)
    await db.matches.update_one({"match_id": match["match_id"]}, {"$set": {"status": "bid_submitted"}})
    await log_activity("bid_submitted", match["supplier_id"], {
        "bid_id": doc["bid_id"], "contract_id": contract_id, "fingerprint": doc["fingerprint"],
        "vendor_name": match["supplier_name"], "simulated": True})
    return {"message": "Simulated bid submitted (sealed)", "bid": sealed.bid_view(doc, contract, user.user_id, user.role)}


# ---------------------------------------------------------------- activity / metrics / map
async def log_activity(event_type: str, user_id: str, details: dict):
    try:
        await db.activity_feed.insert_one({
            "activity_id": f"activity_{uuid.uuid4().hex[:12]}", "event_type": event_type,
            "user_id": user_id, "details": details, "timestamp": datetime.now(timezone.utc).isoformat()})
    except Exception as e:
        logger.error(f"Activity logging failed: {e}")


async def _scope_contract_ids(user: User) -> List[str]:
    if user.role == "buyer":
        q = {"buyer_id": user.user_id}
    elif user.role == "admin":
        q = {}
    else:
        return [m["contract_id"] for m in await db.matches.find({"supplier_id": user.user_id}, {"_id": 0}).to_list(5000)]
    return [c["contract_id"] for c in await db.contracts.find(q, {"_id": 0}).to_list(5000)]


@api_router.get("/metrics/live")
async def get_live_metrics(user: User = Depends(current_user)):
    ids = await _scope_contract_ids(user)
    contracts = await db.contracts.find({"contract_id": {"$in": ids}}, {"_id": 0}).to_list(1000)
    bids = await load_bids({"contract_id": {"$in": ids}})
    total_invites = await db.vendor_invitations.count_documents({"contract_id": {"$in": ids}})
    revealed = [b for b in bids if b.get("revealed")]       # sealed amounts never enter an average
    avg_bid = sum(b["amount_cents"] for b in revealed) / 100 / len(revealed) if revealed else None
    own_targets = [c["target_price"] for c in contracts if c["buyer_id"] == user.user_id]
    return {
        "total_invites": total_invites, "total_bids": len(bids),
        "response_rate": round(len(bids) / total_invites * 100, 1) if total_invites else 0,
        "avg_bid_price": round(avg_bid, 2) if avg_bid is not None else None,
        "avg_target_price": round(sum(own_targets) / len(own_targets), 2) if own_targets else None,
        "invited_vendors": total_invites,
        "active_bids": len([b for b in bids if b["status"] == "submitted"]),
    }


@api_router.get("/activity/feed")
async def get_activity_feed(limit: int = 20, user: User = Depends(current_user)):
    q = {}
    if user.role == "buyer":
        q = {"details.contract_id": {"$in": await _scope_contract_ids(user)}}
    elif user.role == "supplier":
        q = {"user_id": user.user_id}
    acts = await db.activity_feed.find(q, {"_id": 0}).sort("timestamp", -1).limit(limit).to_list(limit)
    return {"activities": acts}


@api_router.get("/ai/best-supplier/{contract_id}")
async def get_best_supplier(contract_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    if contract["buyer_id"] != user.user_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Not authorized")
    if not sealed.is_revealed(contract):
        return {"best_supplier": None, "score": 0, "reason": "Bids are sealed until close"}
    bids = await load_bids({"contract_id": contract_id})
    if not bids:
        return {"best_supplier": None, "score": 0, "reason": "No bids received"}
    best = (await _score_bids(contract, bids))[0]
    reasons = []
    if best["amount"] <= contract["target_price"]:
        reasons.append(f"At or under target (${best['amount']:,.0f})")
    sp = await db.supplier_profiles.find_one({"user_id": best["supplier_id"]}, {"_id": 0})
    if sp and sp.get("rating", 0) > 4:
        reasons.append(f"Rating {sp['rating']}/5 (self-declared, unverified)")
    best["reason"] = ", ".join(reasons)
    return {"best_supplier": best, "score": best["score"], "reason": best["reason"]}


@api_router.get("/map/vendors")
async def get_map_vendors(contract_id: Optional[str] = None, user: User = Depends(current_user)):
    """Suppliers on the map. With contract_id, only that request's matched suppliers.
    Suppliers never see which competitors have bid."""
    show_status = user.role != "supplier"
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
        bid_count = invited = 0
        if show_status:
            scope = {"contract_id": contract_id} if contract_id else {}
            bid_count = await db.bids.count_documents({"supplier_id": s["user_id"], **scope})
            invited = await db.vendor_invitations.count_documents({"vendor_id": s["user_id"], **scope})
        status, color = ("bid_submitted", "green") if bid_count else (("invited", "yellow") if invited else ("none", "blue"))
        out.append({"user_id": s["user_id"], "name": (u or {}).get("name", "Unknown"),
                    "latitude": s["latitude"], "longitude": s["longitude"], "location": s.get("location", ""),
                    "status": status, "color": color, "bid_count": bid_count,
                    "company_name": s.get("company_name", ""), "rating": s.get("rating", 0),
                    "seeded": bool(s.get("seeded")),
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


# ---------------------------------------------------------------- public transparency: fingerprints and chain
async def _public_contract(contract_id: str) -> dict:
    c = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Request not found")
    return await sealed.ensure_closed(db, c)


@api_router.get("/public/requests/{contract_id}/fingerprints")
async def public_fingerprints(contract_id: str):
    """No login needed. Only commitments are public: the amounts stay hidden until close."""
    c = await _public_contract(contract_id)
    bids = await load_bids({"contract_id": contract_id})
    chain = await sealed.verify_chain(db, contract_id)
    return {"contract_id": contract_id, "type": c["type"], "close_at": c["close_at"],
            "closed": sealed.is_closed(c), "revealed": sealed.is_revealed(c),
            "bids": [{"bid_id": b["bid_id"], "fingerprint": b["fingerprint"], "created_at": b["created_at"]} for b in bids],
            "chain_head": chain["head"], "hash_spec": "sha256(JSON.stringify([\"operon-bid-v1\", contract_id, supplier_id, amount_cents, timeline, notes, salt]))"}


@api_router.get("/public/requests/{contract_id}/chain")
async def public_chain(contract_id: str):
    """No login needed. Recomputes every link now and says whether the chain is intact."""
    await _public_contract(contract_id)
    return await sealed.verify_chain(db, contract_id)


@api_router.get("/contracts/{contract_id}/verify-bids")
async def verify_bids(contract_id: str, user: User = Depends(current_user)):
    """Server-side recomputation of every revealed bid hash. The UI also recomputes in the browser."""
    contract = await _get_owned_contract(contract_id, user)
    if not sealed.is_revealed(contract):
        raise HTTPException(status_code=409, detail="Bids are still sealed")
    rows = []
    for b in await load_bids({"contract_id": contract_id}):
        recomputed = sealed.fingerprint_of_doc(b)
        rows.append({"bid_id": b["bid_id"], "published_fingerprint": b["fingerprint"],
                     "recomputed": recomputed, "match": recomputed == b["fingerprint"]})
    return {"all_match": all(r["match"] for r in rows), "bids": rows}


# ---------------------------------------------------------------- trust card
UNVERIFIED_CHECKS = [
    ("Business registration", "no company-registry check is implemented"),
    ("Tax / VAT ID", "no tax-ID validation is implemented"),
    ("Sanctions screening", "no screening is implemented"),
    ("Insurance", "no document check is implemented"),
    ("Certifications (e.g. ISO)", "no document check is implemented"),
    ("Financial standing", "no credit check is implemented"),
    ("Contact identity", "sign-in is a demo login, email ownership is not verified"),
    ("Rating", "self-declared or demo seed value, not independently verified"),
    ("Capacity", "self-declared or demo seed value, not independently verified"),
]


@api_router.get("/suppliers/{supplier_id}/trust-card")
async def trust_card(supplier_id: str, contract_id: str, user: User = Depends(current_user)):
    """Only checks that actually ran appear as passed/failed (with the time they ran).
    Everything else is listed as 'unverified'. No badges are granted by default."""
    contract = await _get_owned_contract(contract_id, user)
    if user.role == "supplier" and user.user_id != supplier_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    prof = await db.supplier_profiles.find_one({"user_id": supplier_id}, {"_id": 0})
    if not prof:
        raise HTTPException(status_code=404, detail="Supplier not found")
    ran = datetime.now(timezone.utc).isoformat()
    checks = []
    ok, dist, note = in_reach(contract, prof)
    checks.append({"check": "Inside the request's reach", "status": "passed" if ok else "failed", "detail": note, "ran_at": ran})
    cat, cat_name = category_score(contract, prof)
    checks.append({"check": "Offers the requested category", "status": "passed" if cat > 0 else "failed",
                   "detail": cat_name or "no matching category in offers", "ran_at": ran})
    mine = await load_bids({"contract_id": contract_id, "supplier_id": supplier_id})
    bid = mine[-1] if mine else None
    if bid and bid.get("revealed"):
        match = sealed.fingerprint_of_doc(bid) == bid["fingerprint"]
        checks.append({"check": "Bid matches its published fingerprint", "status": "passed" if match else "failed",
                       "detail": "recomputed from the revealed fields", "ran_at": ran})
    elif bid:
        checks.append({"check": "Bid matches its published fingerprint", "status": "unverified",
                       "detail": "can only be checked after the request closes", "ran_at": None})
    chain = await sealed.verify_chain(db, contract_id)
    checks.append({"check": "Request event chain intact", "status": "passed" if chain["intact"] else "failed",
                   "detail": f"{chain['length']} events", "ran_at": chain["ran_at"]})
    awards = await db.awards.count_documents({"supplier_id": supplier_id})
    checks.append({"check": "Awards recorded on Operon", "status": "info", "detail": f"{awards} (counted from Operon records)", "ran_at": ran})
    for name, why in UNVERIFIED_CHECKS:
        checks.append({"check": name, "status": "unverified", "detail": why, "ran_at": None})
    return {"supplier_id": supplier_id, "seeded_demo_supplier": bool(prof.get("seeded")), "checks": checks}


# ---------------------------------------------------------------- AI suggestions (firewalled)
async def _firewalled_ai(contract: dict, system: str, prompt: str) -> dict:
    try:
        # the one place sealed bids are decrypted for a defensive reason: to know exactly what must NOT be in a prompt
        bids = await load_bids({"contract_id": contract["contract_id"]}, include_sealed=True)
        ai_firewall.assert_clean([system, prompt], ai_firewall.forbidden_values(contract, bids))
    except (ai_firewall.FirewallViolation, sealed.SealedKeyMissing) as e:
        logger.error(f"AI firewall blocked a prompt: {e}")
        return {"ai_text": None, "ai_source": None, "ai_withheld_by_firewall": True}
    text, source = await llm_complete(system, prompt)
    return {"ai_text": text, "ai_source": source, "ai_withheld_by_firewall": False}


@api_router.get("/ai/buyer-price-suggestion/{contract_id}")
async def buyer_price_suggestion(contract_id: str, user: User = Depends(current_user)):
    """Uses ONLY the request spec, public market ranges and past awards on OTHER requests.
    It never receives sealed bids or the buyer's private target price."""
    contract = await _get_owned_contract(contract_id, user)
    if contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Only the buyer can use this")
    req = ai_firewall.public_request(contract)
    market = public_range(contract.get("category"), contract["type"])
    awards = []
    q = {"type": contract["type"], "contract_id": {"$ne": contract_id}, "simulated_supplier": {"$ne": True}}
    if contract.get("category"):
        q["category"] = contract["category"]
    for a in await db.awards.find(q, {"_id": 0}).sort("created_at", -1).to_list(20):
        awards.append({"quantity_or_hours": a["quantity_or_hours"], "total_usd": a["amount_cents"] / 100,
                       "unit_usd": round(a["amount_cents"] / 100 / a["quantity_or_hours"], 4)})
    qty = contract["quantity_or_hours"]
    suggestion = None
    if awards:
        units = sorted(a["unit_usd"] for a in awards)
        suggestion = {"basis": f"median of {len(awards)} past real award(s) on this platform", "unit_usd": units[len(units) // 2]}
    elif market:
        suggestion = {"basis": "midpoint of the sample demo range (Sample data)", "unit_usd": round((market["low"] + market["high"]) / 2, 4)}
    if suggestion:
        suggestion["total_usd"] = round(suggestion["unit_usd"] * qty, 2)
    if market:
        market = {**market, "total_low_usd": round(market["low"] * qty, 2), "total_high_usd": round(market["high"] * qty, 2)}
    system, prompt = ai_firewall.buyer_price_prompt(req, market or {}, awards)
    ai = await _firewalled_ai(contract, system, prompt)
    ai = _label_ai(ai, rule_text=(
        f"Rule-based estimate: about {suggestion['total_usd']:,.2f} USD, from the {suggestion['basis']}."
        if suggestion else "No real past awards yet and no AI key is configured, so there is no estimate."))
    return {"suggestion": suggestion, "market": market, "past_awards_used": len(awards),
            "inputs_used": {"request": req, "market": market, "past_awards": awards}, **ai,
            "note": "Does not use your target price or any bid."}


def _label_ai(ai: dict, rule_text: str) -> dict:
    """Always say what produced the text. AI output is an estimate from the request text and past awards, not market data."""
    if ai.get("ai_text"):
        ai["label"] = "AI estimate, not market data"
    elif ai.get("ai_withheld_by_firewall"):
        ai["label"] = "Withheld by the AI firewall"
    else:
        ai["ai_text"], ai["ai_source"], ai["label"] = rule_text, "rule_based", "Rule-based estimate, not market data"
    return ai


@api_router.get("/ai/supplier-bid-suggestion/{contract_id}")
async def supplier_bid_suggestion(contract_id: str, user: User = Depends(current_user)):
    """Uses ONLY the request spec, this supplier's own costs and the public range.
    It never receives sealed bids (including this supplier's own) or the buyer's private target price."""
    if user.role != "supplier":
        raise HTTPException(status_code=403, detail="Suppliers only")
    contract = await _get_owned_contract(contract_id, user)
    prof = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    if not prof:
        raise HTTPException(status_code=404, detail="Create a supplier profile first")
    req = ai_firewall.public_request(contract)
    costs = prof.get("costs") or {}
    rng = public_range(contract.get("category"), contract["type"])
    qty = contract["quantity_or_hours"]
    computed = {}
    if costs.get("unit_cost") is not None:
        margin = costs.get("margin_pct") or 0
        computed = {"cost_total_usd": round(costs["unit_cost"] * qty, 2),
                    "cost_plus_total_usd": round(costs["unit_cost"] * qty * (1 + margin / 100), 2)}
        if rng:
            unit = computed["cost_plus_total_usd"] / qty
            computed["vs_public_range"] = "below" if unit < rng["low"] else ("above" if unit > rng["high"] else "within")
    if rng:
        rng = {**rng, "total_low_usd": round(rng["low"] * qty, 2), "total_high_usd": round(rng["high"] * qty, 2)}
    system, prompt = ai_firewall.supplier_bid_prompt(req, costs, rng or {}, computed)
    ai = _label_ai(await _firewalled_ai(contract, system, prompt), rule_text=(
        f"Rule-based estimate: your cost plus margin comes to {computed['cost_plus_total_usd']:,.2f} USD."
        if computed.get("cost_plus_total_usd") else "Set your unit cost and margin in your profile to get an estimate."))
    return {"suggestion_total_usd": computed.get("cost_plus_total_usd"), "computed": computed, "public_range": rng,
            "inputs_used": {"request": req, "own_costs": costs, "public_range": rng}, **ai,
            "note": ("Set your unit cost and margin in your profile to get a cost-plus figure." if not computed
                     else "Based on your own costs and the public range only.")}


# ---------------------------------------------------------------- award, contract record, invoice
async def _invoice_for_award(award: dict) -> dict:
    if not stripe.api_key:
        return {"status": "not_created", "error": "Stripe is not configured"}
    buyer = await db.users.find_one({"user_id": award["buyer_id"]}, {"_id": 0})
    try:
        customer_id = buyer.get("stripe_customer_id") or await asyncio.to_thread(billing.create_customer, buyer)
        await db.users.update_one({"user_id": buyer["user_id"]}, {"$set": {"stripe_customer_id": customer_id}})
        return await asyncio.to_thread(billing.create_award_invoice, customer_id, award)
    except Exception as e:
        logger.error(f"Award invoice failed: {e}")
        return {"status": "not_created", "error": str(e)[:300]}


def _award_out(a: dict, user: User) -> dict:
    out = dict(a)
    if user.user_id != a["buyer_id"] and user.role != "admin":
        out.pop("po_number", None)
        out.pop("tax_id", None)
        out.pop("invoice", None)
    return out


@api_router.post("/contracts/{contract_id}/award")
async def award_contract(contract_id: str, body: AwardCreate, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    if contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Only the buyer can award")
    if not sealed.is_revealed(contract):
        raise HTTPException(status_code=409, detail="Bids are sealed until the request closes. Close it first.")
    if contract.get("award_id"):
        raise HTTPException(status_code=409, detail="Already awarded")
    found = await load_bids({"bid_id": body.bid_id, "contract_id": contract_id})
    if not found:
        raise HTTPException(status_code=404, detail="Bid not found on this request")
    bid = found[0]
    if not bid.get("revealed"):
        raise HTTPException(status_code=409, detail="That bid is still sealed")
    award = {
        "award_id": f"award_{uuid.uuid4().hex[:12]}", "contract_id": contract_id, "bid_id": bid["bid_id"],
        "buyer_id": contract["buyer_id"], "buyer_name": contract["buyer_name"],
        "supplier_id": bid["supplier_id"], "supplier_name": bid["supplier_name"],
        "simulated_supplier": bool(bid.get("simulated")),
        "amount_cents": bid["amount_cents"], "fee_cents": sealed.award_fee_cents(bid["amount_cents"]),
        "fee_rule": "1% of the award, capped at $500", "terms": "net_30",
        "po_number": body.po_number.strip(), "tax_id": body.tax_id.strip(),
        "type": contract["type"], "category": contract.get("category"),
        "quantity_or_hours": contract["quantity_or_hours"], "product": contract["product"],
        "created_at": datetime.now(timezone.utc).isoformat(), "invoice": {"status": "pending"},
    }
    try:
        await db.awards.insert_one(dict(award))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Already awarded")
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {
        "status": "completed", "award_id": award["award_id"], "selected_bid_id": bid["bid_id"],
        "selected_vendor": bid["supplier_name"], "final_amount": bid["amount_cents"] / 100}})
    await db.bids.update_one({"bid_id": bid["bid_id"]}, {"$set": {"status": "awarded"}})
    await db.bids.update_many({"contract_id": contract_id, "bid_id": {"$ne": bid["bid_id"]}}, {"$set": {"status": "not_selected"}})
    await sealed.append_event(db, contract_id, "award", {
        "award_id": award["award_id"], "bid_id": bid["bid_id"], "supplier_id": bid["supplier_id"],
        "amount_cents": bid["amount_cents"], "fee_cents": award["fee_cents"]})
    now = datetime.now(timezone.utc).isoformat()
    bidders = {}
    for b in await load_bids({"contract_id": contract_id}):
        bidders[b["supplier_id"]] = bidders.get(b["supplier_id"], False) or b["bid_id"] == bid["bid_id"]
    for supplier_id, won in bidders.items():          # one notice per supplier, even with two rounds of bids
        await db.inbox.insert_one({
            "inbox_id": f"inbox_{uuid.uuid4().hex[:12]}", "user_id": supplier_id, "contract_id": contract_id,
            "type": "bid_won" if won else "bid_lost", "read": False, "created_at": now,
            "message": (f"You won '{contract['product']}'." if won else
                        f"Your bid on '{contract['product']}' was not selected.")})
    award["invoice"] = await _invoice_for_award(award)
    await db.awards.update_one({"award_id": award["award_id"]}, {"$set": {"invoice": award["invoice"]}})
    await log_activity("contract_completed", user.user_id, {"contract_id": contract_id, "vendor_name": bid["supplier_name"]})
    return _award_out(award, user)


@api_router.get("/contracts/{contract_id}/award")
async def get_award(contract_id: str, user: User = Depends(current_user)):
    contract = await _get_owned_contract(contract_id, user)
    a = await db.awards.find_one({"contract_id": contract_id}, {"_id": 0})
    if not a:
        raise HTTPException(status_code=404, detail="Not awarded yet")
    return _award_out(a, user)


@api_router.post("/awards/{award_id}/invoice")
async def retry_award_invoice(award_id: str, user: User = Depends(current_user)):
    a = await db.awards.find_one({"award_id": award_id}, {"_id": 0})
    if not a or a["buyer_id"] != user.user_id:
        raise HTTPException(status_code=404, detail="Award not found")
    if (a.get("invoice") or {}).get("status") == "created":
        return a["invoice"]
    inv = await _invoice_for_award(a)
    await db.awards.update_one({"award_id": award_id}, {"$set": {"invoice": inv}})
    return inv


# ---------------------------------------------------------------- approved outreach (buyer approves, then we send)
async def _owned_by_buyer(contract_id: str, user: User) -> dict:
    c = await _get_owned_contract(contract_id, user)
    if c["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Only the buyer can do this")
    return c


@api_router.get("/contracts/{contract_id}/outreach/proposal")
async def outreach_proposal(contract_id: str, user: User = Depends(current_user)):
    """The proposed provider list. Nothing is sent by reading it."""
    c = await _owned_by_buyer(contract_id, user)
    rows = []
    for m in await db.matches.find({"contract_id": contract_id}, {"_id": 0}).sort("score", -1).to_list(100):
        email = await outreach.contact_email(db, m["supplier_id"])
        prof = await db.supplier_profiles.find_one({"user_id": m["supplier_id"]}, {"_id": 0}) or {}
        sent = await db.outreach.find_one({"contract_id": contract_id, "supplier_id": m["supplier_id"], "kind": "invite"}, {"_id": 0})
        opted = bool(email) and await outreach.is_opted_out(db, email)
        rows.append({"supplier_id": m["supplier_id"], "name": m["supplier_name"], "score": m["score"],
                     "distance_km": m.get("distance_km"), "location": prof.get("location"),
                     "seeded": bool(prof.get("seeded")), "demo_inbox": bool(prof.get("contact_is_demo_inbox")),
                     "has_email": bool(email), "email_masked": mailer.mask(email) if email else None,
                     "opted_out": opted, "already_contacted": bool(sent),
                     "contact_status": sent["status"] if sent else None,
                     "selectable": bool(email) and not opted and not sent})
    approval = await db.outreach_approvals.find({"contract_id": contract_id}, {"_id": 0}).to_list(50)
    return {"contract_id": contract_id, "providers": rows, "approvals": approval,
            "mode": mailer.mode(), "max_per_request": outreach.MAX_INVITES_PER_REQUEST,
            "allowlist_size": len(mailer.allowlist()),
            "note": (f"Nothing is sent until you approve. At most {outreach.MAX_INVITES_PER_REQUEST} providers per request, one email each. "
                     "If OPERON_EMAIL_ALLOWLIST is set, only those addresses receive email; without an SMTP or Resend config emails are shown on screen.")}


@api_router.post("/contracts/{contract_id}/outreach/approve")
async def outreach_approve(contract_id: str, body: OutreachApprove, user: User = Depends(current_user)):
    c = await _owned_by_buyer(contract_id, user)
    if sealed.is_closed(c) or c.get("round", 1) > 1:
        raise HTTPException(status_code=409, detail="Outreach is only possible while round 1 is open")
    ids = list(dict.fromkeys(body.supplier_ids))
    matched = {m["supplier_id"] for m in await db.matches.find({"contract_id": contract_id}, {"_id": 0}).to_list(500)}
    unknown = [i for i in ids if i not in matched]
    if unknown:
        raise HTTPException(status_code=422, detail="Only providers on the proposed list can be approved")
    already = await db.outreach.count_documents({"contract_id": contract_id, "kind": "invite",
                                                  "status": {"$in": ["sending", "sent", "shown_on_screen", "failed"]}})
    fresh = [i for i in ids if not await db.outreach.find_one({"contract_id": contract_id, "supplier_id": i, "kind": "invite"})]
    if already + len(fresh) > outreach.MAX_INVITES_PER_REQUEST:
        raise HTTPException(status_code=422, detail=f"At most {outreach.MAX_INVITES_PER_REQUEST} providers can be contacted per request "
                                                    f"({already} already contacted)")
    approval = {"approval_id": f"appr_{uuid.uuid4().hex[:12]}", "contract_id": contract_id, "supplier_ids": ids,
                "approved_by": user.user_id, "approved_at": datetime.now(timezone.utc).isoformat()}
    await db.outreach_approvals.insert_one(dict(approval))
    await sealed.append_event(db, contract_id, "outreach_approved", {
        "approval_id": approval["approval_id"], "providers": sorted(outreach.provider_ref(contract_id, i) for i in ids)})
    results = [await outreach.send_outreach(db, c, i, kind="invite", rnd=1) for i in ids]
    return {"approval_id": approval["approval_id"], "results": results}


@api_router.get("/contracts/{contract_id}/outreach")
async def outreach_status(contract_id: str, user: User = Depends(current_user)):
    await _owned_by_buyer(contract_id, user)
    drop = {"_id": 0, "token_hash": 0, "optout_hash": 0, "email_hash": 0}
    rows = await db.outreach.find({"contract_id": contract_id}, drop).sort("created_at", 1).to_list(500)
    for r in rows:
        r["invite_link"] = outreach.invite_link_for(r) if r.get("status") in ("sent", "shown_on_screen") else None
        r.pop("token_enc", None)
    return {"outreach": rows,
            "anchors": await db.anchors.find({"contract_id": contract_id}, {"_id": 0}).sort("created_at", 1).to_list(500)}


@api_router.post("/contracts/{contract_id}/anchors/retry")
async def anchors_retry(contract_id: str, user: User = Depends(current_user)):
    c = await _owned_by_buyer(contract_id, user)
    return {"results": await outreach.send_anchors(db, contract_id, c.get("round", 1), retry=True)}


async def _anchor_hook(db_, contract_id: str, rnd: int):
    await outreach.send_anchors(db_, contract_id, rnd)


sealed.ON_REVEAL = _anchor_hook


# ---------------------------------------------------------------- one-time bid links (no sign-up)
async def _invite_state(token: str):
    doc = await outreach.invite_by_token(db, token)
    if not doc or doc["status"] not in ("sent", "shown_on_screen"):
        raise HTTPException(status_code=404, detail="This link is not valid")
    contract = await db.contracts.find_one({"contract_id": doc["contract_id"]}, {"_id": 0})
    contract = await sealed.ensure_closed(db, contract)
    if await db.optouts.find_one({"email_hash": doc["email_hash"]}):
        state = "opted_out"
    elif doc.get("used_at"):
        state = "used"
    elif sealed.is_closed(contract) or contract.get("round", 1) != doc["round"]:
        state = "closed"
    else:
        state = "open"
    return doc, contract, state


@api_router.get("/invite/{token}")
async def invite_info(token: str):
    doc, contract, state = await _invite_state(token)
    out = {"state": state, "round": doc["round"], "request": outreach.public_request(contract),
           "hash_spec": "sha256(JSON.stringify([\"operon-bid-v1\", contract_id, supplier_id, amount_cents, timeline, notes, salt]))",
           "chain_url": f"{outreach.frontend_url()}/chain/{contract['contract_id']}"}
    if doc.get("bid_id"):
        bid = (await load_bids({"bid_id": doc["bid_id"]}))[0]
        out["my_bid"] = sealed.bid_view(bid, contract, bid["supplier_id"], "supplier")
    return out


@api_router.post("/invite/{token}/bid")
async def invite_bid(token: str, body: InviteBid):
    doc, contract, state = await _invite_state(token)
    if state != "open":
        raise HTTPException(status_code=409, detail={"used": "This link was already used for a bid",
                                                     "closed": "Bidding is closed for this link",
                                                     "opted_out": "This address opted out"}[state])
    if not await outreach.claim_token(db, doc):
        raise HTTPException(status_code=409, detail="This link was already used for a bid")
    try:
        u = await db.users.find_one({"user_id": doc["supplier_id"]}, {"_id": 0}) or {}
        bid = await _submit_real_bid(contract, doc["supplier_id"], u.get("name") or "Invited supplier",
                                     body.amount, body.timeline, body.notes, via="invite_link")
    except BaseException:
        await outreach.release_token(db, doc)      # the bid was not stored, so the link stays usable
        raise
    await db.outreach.update_one({"outreach_id": doc["outreach_id"]}, {"$set": {"bid_id": bid["bid_id"]}})
    head = (await sealed.verify_chain(db, contract["contract_id"]))
    return {"bid_id": bid["bid_id"], "round": bid["round"], "fingerprint": bid["fingerprint"],
            "receipt": "Keep the fingerprint. After the close time the amount and salt are revealed and anyone can recompute it.",
            "chain_head_after_bid": head["head"], "chain_length": head["length"]}


_PAGE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         "<body style='font-family:sans-serif;max-width:520px;margin:48px auto;padding:0 16px'>{}</body>")


@api_router.get("/outreach/optout/{token}", response_class=HTMLResponse)
async def optout_page(token: str):
    """GET changes nothing (mail scanners prefetch links); the button POSTs."""
    if not await db.outreach.find_one({"optout_hash": outreach.token_hash(token)}):
        return HTMLResponse(_PAGE.format("<h3>Link not recognised</h3>"), status_code=404)
    return HTMLResponse(_PAGE.format(
        "<h3>Opt out of Operon emails</h3><p>Press the button and we will not email this address again.</p>"
        f"<form method=post action='{html_escape('/api/outreach/optout/' + token)}'><button type=submit>Opt out</button></form>"))


@api_router.post("/outreach/optout/{token}", response_class=HTMLResponse)
async def optout_do(token: str):
    res = await outreach.record_optout(db, token)
    if not res:
        return HTMLResponse(_PAGE.format("<h3>Link not recognised</h3>"), status_code=404)
    return HTMLResponse(_PAGE.format("<h3>Done</h3><p>This address will not receive further Operon emails.</p>"))


# ---------------------------------------------------------------- best-and-final round
@api_router.post("/contracts/{contract_id}/round-two")
async def open_round_two(contract_id: str, body: RoundTwoCreate, user: User = Depends(current_user)):
    c = await _owned_by_buyer(contract_id, user)
    if c.get("award_id") or c["status"] == "completed":
        raise HTTPException(status_code=409, detail="Already awarded")
    if not sealed.is_revealed(c):
        raise HTTPException(status_code=409, detail="Round 1 bids are still sealed. A second round can only follow the reveal.")
    if c.get("round", 1) != 1:
        raise HTTPException(status_code=409, detail="Only one extra round is allowed")
    now = datetime.now(timezone.utc)
    new_close = body.close_at if body.close_at.tzinfo else body.close_at.replace(tzinfo=timezone.utc)
    if new_close <= now + timedelta(seconds=30) or new_close > now + timedelta(days=30):
        raise HTTPException(status_code=422, detail="close_at must be between 30 seconds and 30 days from now")
    round1 = await load_bids({"contract_id": contract_id, "round": 1})
    if not round1:
        raise HTTPException(status_code=409, detail="No bids in round 1, nobody to ask again")
    notice = outreach.build_round_notice(c, round1, new_close.isoformat())
    won = await db.contracts.find_one_and_update(
        {"contract_id": contract_id, "round": 1, "revealed_at": {"$ne": None}, "status": {"$ne": "completed"}},
        {"$set": {"round": 2, "close_at": new_close.isoformat(), "closed_at": None, "revealed_at": None,
                  "close_reason": None, "status": "bidding", "round_two_opened_at": now.isoformat(),
                  "round1": {"close_at": c["close_at"], "closed_at": c["closed_at"], "revealed_at": c["revealed_at"]}}})
    if not won:
        raise HTTPException(status_code=409, detail="Round two was just opened or the request changed")
    bidders = list(dict.fromkeys(b["supplier_id"] for b in round1))
    await sealed.append_event(db, contract_id, "round_open", {
        "round": 2, "new_close_at": new_close.isoformat(), "notice": notice, "notice_hash": notice["notice_hash"],
        "bidders": sorted(outreach.provider_ref(contract_id, i) for i in bidders)})
    fresh = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    real = [b for b in bidders if not any(x["supplier_id"] == b and x.get("simulated") for x in round1)]
    sent = await outreach.notify_round_two(db, fresh, notice, real)
    return {"round": 2, "close_at": fresh["close_at"], "notice": notice, "notifications": sent,
            "simulated_bidders_not_notified": len(bidders) - len(real)}


# ---------------------------------------------------------------- demo reset
@api_router.post("/admin/demo-reset")
async def admin_demo_reset(user: User = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admins only")
    if not DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo reset is disabled: set OPERON_DEMO_MODE=true on a demo deployment")
    import demo
    return await demo.reset_demo(db, keep_user_ids={user.user_id})


# ---------------------------------------------------------------- in-app notifications
@api_router.get("/inbox")
async def get_inbox(user: User = Depends(current_user)):
    items = await db.inbox.find({"user_id": user.user_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return {"unread": len([i for i in items if not i["read"]]), "items": items}


@api_router.post("/inbox/{inbox_id}/read")
async def mark_read(inbox_id: str, user: User = Depends(current_user)):
    await db.inbox.update_one({"inbox_id": inbox_id, "user_id": user.user_id}, {"$set": {"read": True}})
    return {"ok": True}


# ---------------------------------------------------------------- health
@api_router.get("/health")
async def health():
    mongo_ok = True
    try:
        await asyncio.wait_for(db.users.find_one({}, {"_id": 1}), 3)
    except Exception:
        mongo_ok = False
    body = {"status": "ok" if mongo_ok else "degraded", "mongo": mongo_ok,
            "stripe_configured": bool(stripe.api_key), "anthropic_configured": bool(ANTHROPIC_API_KEY), "ai_provider": ai_provider(), "email_provider": mailer.provider(), "production": PRODUCTION,
            "sealed_key_configured": sealed.key_configured(),
            "email_mode": ("allowlisted_send" if mailer.api_key() else "shown_on_screen"),
            "email_allowlist_size": len(mailer.allowlist()),
            "demo_mode": DEMO_MODE,
            "version": os.environ.get("APP_VERSION", "dev")}
    return JSONResponse(body, status_code=200 if mongo_ok else 503)


# ---------------------------------------------------------------- notifications
async def _send_email(to: str, subject: str, html: str):
    """All account emails go through mailer: allowlist enforced, nothing sent without a key."""
    res = await mailer.send(to, subject, html)
    if res["status"] not in ("sent", "shown_on_screen"):
        logger.info(f"Account email not sent: {res['status']}")


async def notify_new_bid(buyer_id: str, bid_id: str):
    try:
        buyer = await db.users.find_one({"user_id": buyer_id}, {"_id": 0})
        bid = await db.bids.find_one({"bid_id": bid_id}, {"_id": 0})
        contract = await db.contracts.find_one({"contract_id": bid["contract_id"]}, {"_id": 0}) if bid else None
        if not buyer or not bid or not contract:
            return
        await _send_email(buyer["email"], f"New bid for {contract['product']}", (
            f"<h2>New sealed bid</h2><p>A supplier submitted a sealed bid on {contract['product']}. "
            f"Fingerprint {bid['fingerprint'][:16]}... Amounts are revealed when the request closes.</p>"))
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
_close_task = None


async def _sla_loop(interval: int):
    while True:
        try:
            n = await billing.sweep_sla(db)
            if n:
                logger.info(f"SLA sweep checked {n} requests")
        except Exception as e:
            logger.error(f"SLA sweep failed: {e}")
        await asyncio.sleep(interval)


async def _close_loop(interval: int):
    while True:
        try:
            n = await sealed.sweep_closing(db)
            if n:
                logger.info(f"Closed and revealed {n} requests")
        except Exception as e:
            logger.error(f"Close sweep failed: {e}")
        await asyncio.sleep(interval)


@app.get("/health")
async def root_health():
    return await health()


@app.on_event("startup")
async def startup():
    await db.stripe_events.create_index("event_id", unique=True)
    await db.credit_ledger.create_index("event_id", unique=True)
    await db.usage_events.create_index("identifier", unique=True)
    await db.credit_notes.create_index("contract_id", unique=True)
    await db.chain_events.create_index([("contract_id", 1), ("seq", 1)], unique=True)
    await db.awards.create_index("contract_id", unique=True)
    await db.outreach.create_index([("contract_id", 1), ("supplier_id", 1), ("kind", 1), ("round", 1)], unique=True)
    await db.outreach.create_index("token_hash")
    await db.optouts.create_index("email_hash", unique=True)
    await db.anchors.create_index([("contract_id", 1), ("round", 1), ("recipient", 1)], unique=True)
    if not sealed.key_configured():
        logger.error("OPERON_SEALED_KEY is missing or invalid: bids will be refused until it is set")
    global _sla_task, _close_task
    close_interval = int(os.environ.get("OPERON_CLOSE_SWEEP_SECONDS", "30"))
    if close_interval > 0:
        _close_task = asyncio.create_task(_close_loop(close_interval))
    interval = int(os.environ.get("OPERON_SLA_SWEEP_SECONDS", "3600"))
    if interval > 0:
        _sla_task = asyncio.create_task(_sla_loop(interval))
    await db.users.create_index("email", unique=True)
    if PRODUCTION:
        logger.info("Production mode: no suppliers are seeded; real suppliers register themselves")
    else:
        n = await seed_suppliers(db)
        if n:
            logger.info(f"Seeded {n} suppliers")


@app.on_event("shutdown")
async def shutdown_db_client():
    for t in (_sla_task, _close_task):
        if t:
            t.cancel()
    client.close()
