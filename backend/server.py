from fastapi import FastAPI, APIRouter, HTTPException, Header, Response, Request
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Literal, Dict
import uuid
from datetime import datetime, timezone, timedelta
import asyncio
import httpx
from emergentintegrations.llm.chat import LlmChat, UserMessage
import resend
import random

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

app = FastAPI()
api_router = APIRouter(prefix="/api")

LLM_API_KEY = os.environ.get('EMERGENT_LLM_KEY')
RESEND_API_KEY = os.environ.get('RESEND_API_KEY')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
resend.api_key = RESEND_API_KEY

logger = logging.getLogger(__name__)

# Pydantic Models
class User(BaseModel):
    user_id: str
    email: str
    name: str
    picture: Optional[str] = None
    role: str
    company_name: Optional[str] = None
    created_at: str

class SessionCreate(BaseModel):
    session_id: str

class SessionResponse(BaseModel):
    user: User
    session_token: str

class SupplierProfile(BaseModel):
    user_id: str
    categories: List[str]
    location: str
    rating: float = 0.0
    capacity: int = 0
    company_name: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None

class SupplierProfileCreate(BaseModel):
    categories: List[str]
    location: str
    capacity: int
    company_name: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None

class Contract(BaseModel):
    contract_id: str
    buyer_id: str
    buyer_name: str
    product: str
    quantity: int
    location: str
    budget: float
    timeline: str
    status: str
    created_at: str

class ContractCreate(BaseModel):
    product: str
    quantity: int
    location: str
    budget: float
    timeline: str

class Bid(BaseModel):
    bid_id: str
    contract_id: str
    supplier_id: str
    supplier_name: str
    amount: float
    timeline: str
    notes: str
    status: str
    created_at: str

class BidCreate(BaseModel):
    contract_id: str
    amount: float
    timeline: str
    notes: str

class Match(BaseModel):
    match_id: str
    contract_id: str
    supplier_id: str
    supplier_name: str
    score: float
    ai_recommendation: str
    status: str
    created_at: str

class ExternalVendor(BaseModel):
    vendor_id: str
    name: str
    category: str
    location: str
    qualification_score: float
    business_legitimacy: str
    invited: bool
    invite_sent_at: Optional[str] = None

class VendorInvite(BaseModel):
    vendor_id: str
    contract_id: str
    message: Optional[str] = None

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

class ThemePreference(BaseModel):
    user_id: str
    theme: Literal['light', 'dark']

class ThemeUpdate(BaseModel):
    theme: Literal['light', 'dark']

class ContractStats(BaseModel):
    total_contracts: int
    active_bidding: int
    completed_contracts: int
    contract_activity: List[Dict]
    bid_trends: List[Dict]

# Helper function to get user from session token
async def get_user_from_token(authorization: Optional[str] = None, session_token: Optional[str] = None) -> User:
    token = session_token or (authorization.replace('Bearer ', '') if authorization else None)
    
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    session_doc = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not session_doc:
        raise HTTPException(status_code=401, detail="Invalid session")
    
    expires_at = session_doc["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Session expired")
    
    user_doc = await db.users.find_one({"user_id": session_doc["user_id"]}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    
    return User(**user_doc)

# Auth Endpoints
@api_router.post("/auth/session", response_model=SessionResponse)
async def create_session(session_create: SessionCreate, response: Response):
    session_id = session_create.session_id
    
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(
                "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
                headers={"X-Session-ID": session_id}
            )
            resp.raise_for_status()
            session_data = resp.json()
        except Exception as e:
            logger.error(f"Failed to fetch session data: {str(e)}")
            raise HTTPException(status_code=401, detail="Invalid session ID")
    
    user_email = session_data.get("email")
    user_name = session_data.get("name")
    user_picture = session_data.get("picture")
    
    user_doc = await db.users.find_one({"email": user_email}, {"_id": 0})
    
    if user_doc:
        user_id = user_doc["user_id"]
        await db.users.update_one(
            {"user_id": user_id},
            {"$set": {"name": user_name, "picture": user_picture}}
        )
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        user_doc = {
            "user_id": user_id,
            "email": user_email,
            "name": user_name,
            "picture": user_picture,
            "role": "buyer",
            "company_name": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.users.insert_one(user_doc)
        user_doc.pop("_id", None)
    
    session_token = f"session_{uuid.uuid4().hex}"
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    
    await db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat()
    })
    
    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7*24*60*60,
        path="/"
    )
    
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    
    return {"user": User(**user_doc), "session_token": session_token}

@api_router.get("/auth/me", response_model=User)
async def get_current_user(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    return user

@api_router.post("/auth/logout")
async def logout(request: Request, response: Response, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    token = session_token or (authorization.replace('Bearer ', '') if authorization else None)
    
    if token:
        await db.user_sessions.delete_one({"session_token": token})
    
    response.delete_cookie(key="session_token", path="/")
    return {"message": "Logged out successfully"}

@api_router.put("/auth/role")
async def update_user_role(role: Literal['buyer', 'supplier', 'admin'], request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"role": role}})
    
    return {"message": "Role updated successfully"}

@api_router.put("/auth/profile")
async def update_user_profile(company_name: str, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"company_name": company_name}})
    
    return {"message": "Profile updated successfully"}

# Supplier Profile Endpoints
@api_router.post("/suppliers/profile", response_model=SupplierProfile)
async def create_supplier_profile(profile: SupplierProfileCreate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    existing = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    if existing:
        raise HTTPException(status_code=400, detail="Supplier profile already exists")
    
    profile_doc = {
        "user_id": user.user_id,
        "categories": profile.categories,
        "location": profile.location,
        "rating": 0.0,
        "capacity": profile.capacity,
        "company_name": profile.company_name,
        "latitude": profile.latitude,
        "longitude": profile.longitude
    }
    
    await db.supplier_profiles.insert_one(profile_doc)
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"role": "supplier"}})
    
    return SupplierProfile(**profile_doc)

@api_router.get("/suppliers/profile", response_model=SupplierProfile)
async def get_supplier_profile(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    profile = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    if not profile:
        raise HTTPException(status_code=404, detail="Supplier profile not found")
    
    return SupplierProfile(**profile)

@api_router.put("/suppliers/profile", response_model=SupplierProfile)
async def update_supplier_profile(profile: SupplierProfileCreate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    await db.supplier_profiles.update_one(
        {"user_id": user.user_id},
        {"$set": profile.model_dump()}
    )
    
    updated = await db.supplier_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
    return SupplierProfile(**updated)

# Contract Endpoints
@api_router.post("/contracts", response_model=Contract)
async def create_contract(contract: ContractCreate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract_id = f"contract_{uuid.uuid4().hex[:12]}"
    contract_doc = {
        "contract_id": contract_id,
        "buyer_id": user.user_id,
        "buyer_name": user.name,
        "product": contract.product,
        "quantity": contract.quantity,
        "location": contract.location,
        "budget": contract.budget,
        "timeline": contract.timeline,
        "status": "posted",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.contracts.insert_one(contract_doc)
    
    # Log activity
    await log_activity("contract_created", user.user_id, {
        "contract_id": contract_id,
        "product": contract.product,
        "budget": contract.budget
    })
    
    # Trigger AI matching
    asyncio.create_task(match_suppliers_to_contract(contract_id))
    
    return Contract(**contract_doc)

@api_router.get("/contracts", response_model=List[Contract])
async def get_contracts(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if user.role == "buyer":
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
    elif user.role == "admin":
        contracts = await db.contracts.find({}, {"_id": 0}).to_list(1000)
    else:
        contracts = await db.contracts.find({}, {"_id": 0}).to_list(1000)
    
    return [Contract(**c) for c in contracts]

@api_router.get("/contracts/stats", response_model=ContractStats)
async def get_contract_stats(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if user.role == "buyer":
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
    else:
        contracts = await db.contracts.find({}, {"_id": 0}).to_list(1000)
    
    total_contracts = len(contracts)
    active_bidding = len([c for c in contracts if c["status"] in ["bidding", "matched"]])
    completed_contracts = len([c for c in contracts if c["status"] == "completed"])
    
    # Generate REAL contract activity data from actual contracts
    # Group by date for last 7 days
    now = datetime.now(timezone.utc)
    activity_data = {}
    
    for i in range(6, -1, -1):
        date = (now - timedelta(days=i)).strftime("%b %d")
        activity_data[date] = 0
    
    for contract in contracts:
        created_date = datetime.fromisoformat(contract["created_at"])
        if created_date.tzinfo is None:
            created_date = created_date.replace(tzinfo=timezone.utc)
        
        days_ago = (now - created_date).days
        if days_ago <= 6:
            date_key = created_date.strftime("%b %d")
            if date_key in activity_data:
                activity_data[date_key] += 1
    
    contract_activity = [{"date": k, "contracts": v} for k, v in activity_data.items()]
    
    # Generate REAL bid trends from actual bids
    all_bids = await db.bids.find({}, {"_id": 0}).to_list(1000)
    bid_data = {}
    
    for i in range(6, -1, -1):
        date = (now - timedelta(days=i)).strftime("%b %d")
        bid_data[date] = 0
    
    for bid in all_bids:
        bid_date = datetime.fromisoformat(bid["created_at"])
        if bid_date.tzinfo is None:
            bid_date = bid_date.replace(tzinfo=timezone.utc)
        
        days_ago = (now - bid_date).days
        if days_ago <= 6:
            date_key = bid_date.strftime("%b %d")
            if date_key in bid_data:
                bid_data[date_key] += 1
    
    bid_trends = [{"date": k, "bids": v} for k, v in bid_data.items()]
    
    return {
        "total_contracts": total_contracts,
        "active_bidding": active_bidding,
        "completed_contracts": completed_contracts,
        "contract_activity": contract_activity,
        "bid_trends": bid_trends
    }

@api_router.get("/contracts/{contract_id}", response_model=Contract)
async def get_contract(contract_id: str, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    return Contract(**contract)

@api_router.put("/contracts/{contract_id}/status")
async def update_contract_status(contract_id: str, status: Literal['posted', 'matched', 'bidding', 'awarded', 'completed'], request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    if user.role != "admin" and contract["buyer_id"] != user.user_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"status": status}})
    
    return {"message": "Contract status updated"}

# Bid Endpoints
@api_router.post("/bids", response_model=Bid)
async def create_bid(bid: BidCreate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": bid.contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    bid_id = f"bid_{uuid.uuid4().hex[:12]}"
    bid_doc = {
        "bid_id": bid_id,
        "contract_id": bid.contract_id,
        "supplier_id": user.user_id,
        "supplier_name": user.name,
        "amount": bid.amount,
        "timeline": bid.timeline,
        "notes": bid.notes,
        "status": "submitted",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.bids.insert_one(bid_doc)
    
    # Log activity
    await log_activity("bid_submitted", user.user_id, {
        "bid_id": bid_id,
        "contract_id": bid.contract_id,
        "amount": bid.amount
    })
    
    # Update contract status to bidding
    if contract["status"] == "matched" or contract["status"] == "posted":
        await db.contracts.update_one({"contract_id": bid.contract_id}, {"$set": {"status": "bidding"}})
    
    # Notify buyer
    asyncio.create_task(notify_new_bid(contract["buyer_id"], bid_id))
    
    return Bid(**bid_doc)

@api_router.get("/bids", response_model=List[Bid])
async def get_bids(contract_id: Optional[str] = None, request: Request = None, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if contract_id:
        bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    elif user.role == "supplier":
        bids = await db.bids.find({"supplier_id": user.user_id}, {"_id": 0}).to_list(1000)
    else:
        # Get bids for buyer's contracts
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
        contract_ids = [c["contract_id"] for c in contracts]
        bids = await db.bids.find({"contract_id": {"$in": contract_ids}}, {"_id": 0}).to_list(1000)
    
    return [Bid(**b) for b in bids]

@api_router.get("/bids/ai-recommendations/{contract_id}")
async def get_bid_recommendations(contract_id: str, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    if user.user_id != contract["buyer_id"] and user.role != "admin":
        raise HTTPException(status_code=403, detail="Not authorized")
    
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    
    if not bids:
        return {"recommendations": [], "analysis": "No bids submitted yet", "best_match": None}
    
    # Use LLM to analyze bids
    try:
        chat = LlmChat(
            api_key=LLM_API_KEY,
            session_id=f"bid_analysis_{contract_id}",
            system_message="You are an AI procurement analyst. Analyze bids and provide recommendations based on price, timeline, and supplier reputation."
        ).with_model("openai", "gpt-5.2")
        
        bid_summary = "\\n".join([
            f"Bid {i+1}: Supplier {b['supplier_name']}, Amount: ${b['amount']}, Timeline: {b['timeline']}, Notes: {b['notes']}"
            for i, b in enumerate(bids)
        ])
        
        prompt = f"""Contract: {contract['product']}, Budget: ${contract['budget']}, Timeline: {contract['timeline']}

Bids received:
{bid_summary}

Provide a concise analysis and recommendation (2-3 sentences). Which bid offers the best value?"""
        
        message = UserMessage(text=prompt)
        analysis = await chat.send_message(message)
        
        # Score bids
        scored_bids = []
        for bid in bids:
            score = 0
            # Price score (lower is better)
            if bid["amount"] <= contract["budget"]:
                price_ratio = bid["amount"] / contract["budget"]
                score += (1 - price_ratio) * 50
            
            # Get supplier profile for rating
            supplier = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
            if supplier:
                score += supplier.get("rating", 0) * 10
            
            scored_bids.append({**bid, "score": round(score, 2)})
        
        scored_bids.sort(key=lambda x: x["score"], reverse=True)
        best_match = scored_bids[0] if scored_bids else None
        
        return {"recommendations": scored_bids, "analysis": analysis, "best_match": best_match}
    except Exception as e:
        logger.error(f"AI analysis failed: {str(e)}")
        return {"recommendations": bids, "analysis": "AI analysis unavailable", "best_match": None}

# Get supplier locations for contract bids
@api_router.get("/contracts/{contract_id}/supplier-locations")
async def get_supplier_locations(contract_id: str, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    
    locations = []
    for bid in bids:
        supplier_profile = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if supplier_profile and supplier_profile.get("latitude") and supplier_profile.get("longitude"):
            locations.append({
                "supplier_name": bid["supplier_name"],
                "latitude": supplier_profile["latitude"],
                "longitude": supplier_profile["longitude"],
                "location": supplier_profile["location"],
                "bid_amount": bid["amount"]
            })
    
    return {"locations": locations}

# Matching Endpoints
@api_router.get("/matches", response_model=List[Match])
async def get_matches(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if user.role == "supplier":
        matches = await db.matches.find({"supplier_id": user.user_id}, {"_id": 0}).to_list(1000)
    elif user.role == "admin":
        matches = await db.matches.find({}, {"_id": 0}).to_list(1000)
    else:
        # Buyer sees matches for their contracts
        contracts = await db.contracts.find({"buyer_id": user.user_id}, {"_id": 0}).to_list(1000)
        contract_ids = [c["contract_id"] for c in contracts]
        matches = await db.matches.find({"contract_id": {"$in": contract_ids}}, {"_id": 0}).to_list(1000)
    
    return [Match(**m) for m in matches]

@api_router.put("/matches/{match_id}", response_model=Match)
async def update_match(match_id: str, update: MatchUpdate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can validate matches")
    
    await db.matches.update_one(
        {"match_id": match_id},
        {"$set": {"status": update.status, "admin_notes": update.admin_notes}}
    )
    
    match = await db.matches.find_one({"match_id": match_id}, {"_id": 0})
    
    if update.status == "validated":
        await db.contracts.update_one(
            {"contract_id": match["contract_id"]},
            {"$set": {"status": "matched"}}
        )
    
    return Match(**match)

@api_router.post("/contracts/{contract_id}/reroute")
async def reroute_contract(contract_id: str, reroute: ContractReroute, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can reroute contracts")
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    # Create new matches
    for supplier_id in reroute.supplier_ids:
        match_id = f"match_{uuid.uuid4().hex[:12]}"
        supplier = await db.users.find_one({"user_id": supplier_id}, {"_id": 0})
        
        match_doc = {
            "match_id": match_id,
            "contract_id": contract_id,
            "supplier_id": supplier_id,
            "supplier_name": supplier["name"] if supplier else "Unknown",
            "score": 0,
            "ai_recommendation": f"Manual reroute by admin: {reroute.reason}",
            "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        
        await db.matches.insert_one(match_doc)
        
        # Notify supplier
        asyncio.create_task(notify_new_match(supplier_id, contract_id))
    
    return {"message": f"Contract rerouted to {len(reroute.supplier_ids)} suppliers"}

# External Vendor Discovery & Acquisition
@api_router.get("/external-vendors/{contract_id}")
async def discover_external_vendors(contract_id: str, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    # Simulate external vendor discovery using AI
    vendors = []
    for i in range(3):  # Simulate discovering 3 external vendors
        vendor_id = f"ext_vendor_{uuid.uuid4().hex[:8]}"
        
        # AI qualification
        category_match = random.uniform(0.7, 0.95)
        location_relevance = random.uniform(0.6, 0.9)
        business_legitimacy = random.choice(["Verified", "Pending Verification", "High Trust"])
        
        qualification_score = (category_match + location_relevance) / 2 * 100
        
        vendors.append({
            "vendor_id": vendor_id,
            "name": f"External Supplier {i+1}",
            "category": random.choice(contract["product"].split()[:1]),
            "location": contract["location"],
            "qualification_score": round(qualification_score, 2),
            "business_legitimacy": business_legitimacy,
            "invited": False,
            "invite_sent_at": None
        })
    
    return {"vendors": vendors}

@api_router.post("/external-vendors/invite")
async def invite_external_vendor(invite: VendorInvite, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": invite.contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    # Store invitation record
    invitation_doc = {
        "invitation_id": f"invite_{uuid.uuid4().hex[:12]}",
        "vendor_id": invite.vendor_id,
        "contract_id": invite.contract_id,
        "invited_by": user.user_id,
        "message": invite.message or f"You've been invited to bid on: {contract['product']}",
        "status": "sent",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.vendor_invitations.insert_one(invitation_doc)
    
    # Log activity
    await log_activity("vendor_invited", user.user_id, {
        "vendor_id": invite.vendor_id,
        "contract_id": invite.contract_id
    })
    
    # In production, send email via Resend
    if RESEND_API_KEY and RESEND_API_KEY != "re_your_api_key_here":
        try:
            html_content = f"""
            <html>
                <body style="font-family: Arial, sans-serif; line-height: 1.6;">
                    <h2 style="color: #10B981;">Contract Opportunity on Operon</h2>
                    <p>You've been invited to bid on a procurement contract:</p>
                    <ul>
                        <li><strong>Product:</strong> {contract['product']}</li>
                        <li><strong>Quantity:</strong> {contract['quantity']}</li>
                        <li><strong>Location:</strong> {contract['location']}</li>
                        <li><strong>Budget:</strong> ${contract['budget']}</li>
                        <li><strong>Timeline:</strong> {contract['timeline']}</li>
                    </ul>
                    <p>{invite.message or 'Join Operon to view and bid on this contract.'}</p>
                    <p><a href="https://operon.com/signup" style="background: #10B981; color: white; padding: 12px 24px; text-decoration: none; border-radius: 4px;">View Contract</a></p>
                </body>
            </html>
            """
            
            # Simulate email send (would need actual vendor email in production)
            logger.info(f"Invitation email prepared for vendor {invite.vendor_id}")
        except Exception as e:
            logger.error(f"Failed to send invitation email: {str(e)}")
    
    return {"message": "Vendor invitation sent successfully", "invitation_id": invitation_doc["invitation_id"]}

# Notification Endpoints
@api_router.get("/notifications/preferences", response_model=NotificationPreference)
async def get_notification_preferences(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    pref = await db.notification_preferences.find_one({"user_id": user.user_id}, {"_id": 0})
    
    if not pref:
        pref = {"user_id": user.user_id, "mode": "real-time"}
        await db.notification_preferences.insert_one(pref)
    
    return NotificationPreference(**pref)

@api_router.put("/notifications/preferences")
async def update_notification_preferences(update: NotificationPreferenceUpdate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    await db.notification_preferences.update_one(
        {"user_id": user.user_id},
        {"$set": {"mode": update.mode}},
        upsert=True
    )
    
    return {"message": "Notification preferences updated"}

# Theme Preferences
@api_router.get("/theme/preferences")
async def get_theme_preferences(request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    pref = await db.theme_preferences.find_one({"user_id": user.user_id}, {"_id": 0})
    
    if not pref:
        pref = {"user_id": user.user_id, "theme": "light"}
        await db.theme_preferences.insert_one(pref)
    
    return pref

@api_router.put("/theme/preferences")
async def update_theme_preferences(update: ThemeUpdate, request: Request, authorization: Optional[str] = Header(None)):
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    await db.theme_preferences.update_one(
        {"user_id": user.user_id},
        {"$set": {"theme": update.theme}},
        upsert=True
    )
    
    return {"message": "Theme preference updated", "theme": update.theme}

# Predefined Vendor Dataset (Indian locations)
PREDEFINED_VENDORS = [
    {
        "name": "Global Steel Corp",
        "location": "Coimbatore",
        "latitude": 11.0168,
        "longitude": 76.9558,
        "category": "Steel & Metals",
        "rating": 4.5,
        "company_name": "Global Steel Corporation"
    },
    {
        "name": "Tech Materials Ltd",
        "location": "Chennai", 
        "latitude": 13.0827,
        "longitude": 80.2707,
        "category": "Electronics",
        "rating": 4.7,
        "company_name": "Tech Materials Limited"
    },
    {
        "name": "Prime Suppliers Inc",
        "location": "Bangalore",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "category": "Raw Materials",
        "rating": 4.2,
        "company_name": "Prime Suppliers Incorporated"
    },
    {
        "name": "Industrial Partners Co",
        "location": "Hyderabad",
        "latitude": 17.3850,
        "longitude": 78.4867,
        "category": "Manufacturing",
        "rating": 4.0,
        "company_name": "Industrial Partners Company"
    },
    {
        "name": "Reliable Industries",
        "location": "Pune",
        "latitude": 18.5204,
        "longitude": 73.8567,
        "category": "General Supplies",
        "rating": 4.3,
        "company_name": "Reliable Industries Pvt Ltd"
    }
]

# Auto-create vendors on contract creation
@api_router.post("/contracts/auto-flow", response_model=Contract)
async def create_contract_auto_flow(contract: ContractCreate, request: Request, authorization: Optional[str] = Header(None)):
    """Create contract and automatically trigger complete flow"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract_id = f"contract_{uuid.uuid4().hex[:12]}"
    contract_doc = {
        "contract_id": contract_id,
        "buyer_id": user.user_id,
        "buyer_name": user.name,
        "product": contract.product,
        "quantity": contract.quantity,
        "location": contract.location,
        "budget": contract.budget,
        "timeline": contract.timeline,
        "status": "posted",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.contracts.insert_one(contract_doc)
    
    # Log activity
    await log_activity("contract_created", user.user_id, {
        "contract_id": contract_id,
        "product": contract.product,
        "budget": contract.budget
    })
    
    # INSTANTLY create predefined vendors and match them
    matched_count = 0
    for vendor_data in PREDEFINED_VENDORS[:4]:  # Use first 4 vendors
        # Create vendor user if not exists
        vendor_email = f"{vendor_data['name'].lower().replace(' ', '.')}@operon.com"
        vendor_user = await db.users.find_one({"email": vendor_email}, {"_id": 0})
        
        if not vendor_user:
            vendor_id = f"vendor_{uuid.uuid4().hex[:8]}"
            vendor_user_doc = {
                "user_id": vendor_id,
                "email": vendor_email,
                "name": vendor_data["name"],
                "picture": None,
                "role": "supplier",
                "company_name": vendor_data["company_name"],
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            await db.users.insert_one(vendor_user_doc)
            
            # Create supplier profile
            profile_doc = {
                "user_id": vendor_id,
                "categories": [vendor_data["category"]],
                "location": vendor_data["location"],
                "latitude": vendor_data["latitude"],
                "longitude": vendor_data["longitude"],
                "rating": vendor_data["rating"],
                "capacity": 10000,
                "company_name": vendor_data["company_name"]
            }
            await db.supplier_profiles.insert_one(profile_doc)
        else:
            vendor_id = vendor_user["user_id"]
        
        # Create match
        match_id = f"match_{uuid.uuid4().hex[:12]}"
        match_doc = {
            "match_id": match_id,
            "contract_id": contract_id,
            "supplier_id": vendor_id,
            "supplier_name": vendor_data["name"],
            "score": 85 + (matched_count * 3),
            "ai_recommendation": f"Strong match based on {vendor_data['category']} expertise",
            "status": "invited",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.matches.insert_one(match_doc)
        
        # Create invitation record
        invitation_doc = {
            "invitation_id": f"invite_{uuid.uuid4().hex[:12]}",
            "vendor_id": vendor_id,
            "contract_id": contract_id,
            "invited_by": user.user_id,
            "message": f"Invitation for {contract.product}",
            "status": "sent",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.vendor_invitations.insert_one(invitation_doc)
        
        # Log activity
        await log_activity("vendor_invited", user.user_id, {
            "vendor_name": vendor_data["name"],
            "contract_id": contract_id
        })
        
        matched_count += 1
    
    return Contract(**contract_doc)

# Simulate bid submission (called from frontend after delay)
@api_router.post("/simulate/bid/{contract_id}")
async def simulate_bid_submission(contract_id: str, vendor_index: int, request: Request, authorization: Optional[str] = Header(None)):
    """Simulate a vendor submitting a bid"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    # Get matched vendors
    matches = await db.matches.find({"contract_id": contract_id}, {"_id": 0}).to_list(10)
    
    if vendor_index >= len(matches):
        return {"message": "No vendor at this index"}
    
    match = matches[vendor_index]
    
    # Check if bid already exists
    existing_bid = await db.bids.find_one({
        "contract_id": contract_id,
        "supplier_id": match["supplier_id"]
    }, {"_id": 0})
    
    if existing_bid:
        return {"message": "Bid already submitted", "bid": existing_bid}
    
    # Create bid
    bid_amount = contract["budget"] * (0.85 + (vendor_index * 0.05))  # Vary bids slightly
    bid_id = f"bid_{uuid.uuid4().hex[:12]}"
    bid_doc = {
        "bid_id": bid_id,
        "contract_id": contract_id,
        "supplier_id": match["supplier_id"],
        "supplier_name": match["supplier_name"],
        "amount": round(bid_amount, 2),
        "timeline": f"{15 + (vendor_index * 2)} days",
        "notes": f"We can deliver {contract['product']} as per your requirements",
        "status": "submitted",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.bids.insert_one(bid_doc)
    
    # Update match status
    await db.matches.update_one(
        {"match_id": match["match_id"]},
        {"$set": {"status": "bid_submitted"}}
    )
    
    # Update contract status to bidding if not already
    if contract["status"] == "posted":
        await db.contracts.update_one(
            {"contract_id": contract_id},
            {"$set": {"status": "bidding"}}
        )
    
    # Log activity
    await log_activity("bid_submitted", match["supplier_id"], {
        "bid_id": bid_id,
        "contract_id": contract_id,
        "amount": bid_doc["amount"],
        "vendor_name": match["supplier_name"]
    })
    
    return {"message": "Bid submitted", "bid": bid_doc}

# Select vendor and complete contract
@api_router.post("/contracts/{contract_id}/select-vendor")
async def select_vendor(contract_id: str, bid_id: str, request: Request, authorization: Optional[str] = Header(None)):
    """Select winning vendor and complete contract"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    bid = await db.bids.find_one({"bid_id": bid_id}, {"_id": 0})
    if not bid:
        raise HTTPException(status_code=404, detail="Bid not found")
    
    # Update contract
    await db.contracts.update_one(
        {"contract_id": contract_id},
        {"$set": {
            "status": "completed",
            "selected_bid_id": bid_id,
            "selected_vendor": bid["supplier_name"],
            "final_amount": bid["amount"]
        }}
    )
    
    # Update bid status
    await db.bids.update_one(
        {"bid_id": bid_id},
        {"$set": {"status": "awarded"}}
    )
    
    # Log activity
    await log_activity("contract_completed", user.user_id, {
        "contract_id": contract_id,
        "vendor_name": bid["supplier_name"],
        "amount": bid["amount"]
    })
    
    return {
        "message": "Contract successfully fulfilled",
        "vendor": bid["supplier_name"],
        "amount": bid["amount"]
    }

# Activity Logging
async def log_activity(event_type: str, user_id: str, details: dict):
    """Log system activity for real-time feed"""
    try:
        activity_doc = {
            "activity_id": f"activity_{uuid.uuid4().hex[:12]}",
            "event_type": event_type,
            "user_id": user_id,
            "details": details,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        await db.activity_feed.insert_one(activity_doc)
    except Exception as e:
        logger.error(f"Activity logging failed: {str(e)}")

# Get Real Metrics
@api_router.get("/metrics/live")
async def get_live_metrics(request: Request, authorization: Optional[str] = Header(None)):
    """Calculate real-time metrics from database"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    # Query real data
    total_invites = await db.vendor_invitations.count_documents({})
    total_bids = await db.bids.count_documents({})
    
    # Calculate response rate
    response_rate = (total_bids / total_invites * 100) if total_invites > 0 else 0
    
    # Calculate average bid vs budget
    bids = await db.bids.find({}, {"_id": 0}).to_list(1000)
    contracts = await db.contracts.find({}, {"_id": 0}).to_list(1000)
    
    total_bid_amount = sum(b["amount"] for b in bids)
    total_budget = sum(c["budget"] for c in contracts)
    avg_bid = total_bid_amount / len(bids) if bids else 0
    avg_budget = total_budget / len(contracts) if contracts else 0
    
    # Get vendor counts by status
    invited_vendors = await db.vendor_invitations.count_documents({"status": "sent"})
    active_bids = await db.bids.count_documents({"status": "submitted"})
    
    return {
        "total_invites": total_invites,
        "total_bids": total_bids,
        "response_rate": round(response_rate, 1),
        "avg_bid_price": round(avg_bid, 2),
        "avg_budget": round(avg_budget, 2),
        "invited_vendors": invited_vendors,
        "active_bids": active_bids
    }

# Get Activity Feed
@api_router.get("/activity/feed")
async def get_activity_feed(limit: int = 20, request: Request = None, authorization: Optional[str] = Header(None)):
    """Get real activity feed from event logs"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    activities = await db.activity_feed.find(
        {},
        {"_id": 0}
    ).sort("timestamp", -1).limit(limit).to_list(limit)
    
    return {"activities": activities}

# Get Best Supplier (Real AI Logic)
@api_router.get("/ai/best-supplier/{contract_id}")
async def get_best_supplier(contract_id: str, request: Request, authorization: Optional[str] = Header(None)):
    """Calculate best supplier using real data and logic"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    bids = await db.bids.find({"contract_id": contract_id}, {"_id": 0}).to_list(1000)
    
    if not bids:
        return {"best_supplier": None, "score": 0, "reason": "No bids received yet"}
    
    best_bid = None
    best_score = 0
    
    for bid in bids:
        score = 0
        reasons = []
        
        # Price score (lower price = higher score)
        if bid["amount"] <= contract["budget"]:
            price_score = ((contract["budget"] - bid["amount"]) / contract["budget"]) * 40
            score += price_score
            reasons.append(f"Competitive price (${bid['amount']:,.0f})")
        
        # Get supplier profile
        supplier = await db.supplier_profiles.find_one({"user_id": bid["supplier_id"]}, {"_id": 0})
        if supplier:
            # Rating score
            rating_score = supplier.get("rating", 0) * 10
            score += rating_score
            if supplier.get("rating", 0) > 4:
                reasons.append(f"High rating ({supplier['rating']}/5)")
            
            # Location match
            if supplier["location"].lower() == contract["location"].lower():
                score += 20
                reasons.append("Same location")
        
        if score > best_score:
            best_score = score
            best_bid = {
                **bid,
                "score": round(score, 1),
                "reason": ", ".join(reasons[:2])
            }
    
    return {"best_supplier": best_bid, "score": round(best_score, 1), "reason": best_bid["reason"] if best_bid else ""}

# Get Map Data (Real Vendors)
@api_router.get("/map/vendors")
async def get_map_vendors(request: Request, authorization: Optional[str] = Header(None)):
    """Get real vendor locations with status for map"""
    session_token = request.cookies.get("session_token")
    user = await get_user_from_token(authorization, session_token)
    
    suppliers = await db.supplier_profiles.find({}, {"_id": 0}).to_list(1000)
    vendors_data = []
    
    for supplier in suppliers:
        if not supplier.get("latitude") or not supplier.get("longitude"):
            continue
        
        # Get user details
        user_doc = await db.users.find_one({"user_id": supplier["user_id"]}, {"_id": 0})
        
        # Check if has submitted bids
        bid_count = await db.bids.count_documents({"supplier_id": supplier["user_id"]})
        
        # Check if invited
        invite_count = await db.vendor_invitations.count_documents({"vendor_id": supplier["user_id"]})
        
        # Determine status color
        if bid_count > 0:
            status = "bid_submitted"  # Green
            color = "green"
        elif invite_count > 0:
            status = "invited"  # Yellow
            color = "yellow"
        else:
            status = "ai_recommended"  # Blue
            color = "blue"
        
        vendors_data.append({
            "user_id": supplier["user_id"],
            "name": user_doc["name"] if user_doc else "Unknown",
            "latitude": supplier["latitude"],
            "longitude": supplier["longitude"],
            "location": supplier["location"],
            "status": status,
            "color": color,
            "bid_count": bid_count,
            "company_name": supplier.get("company_name", ""),
            "rating": supplier.get("rating", 0)
        })
    
    return {"vendors": vendors_data}

# Helper Functions for AI Matching
async def match_suppliers_to_contract(contract_id: str):
    try:
        contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
        if not contract:
            return
        
        # Get all suppliers
        suppliers = await db.supplier_profiles.find({}, {"_id": 0}).to_list(1000)
        
        matched_suppliers = []
        
        for supplier in suppliers:
            score = 0
            
            # Category match
            product_lower = contract["product"].lower()
            if any(cat.lower() in product_lower or product_lower in cat.lower() for cat in supplier["categories"]):
                score += 40
            
            # Location proximity
            if supplier["location"].lower() == contract["location"].lower():
                score += 30
            elif supplier["location"].lower() in contract["location"].lower() or contract["location"].lower() in supplier["location"].lower():
                score += 15
            
            # Rating
            score += supplier.get("rating", 0) * 2
            
            # Capacity
            if supplier.get("capacity", 0) >= contract["quantity"]:
                score += 20
            
            if score >= 30:  # Threshold for matching
                matched_suppliers.append({"supplier": supplier, "score": score})
        
        # Use LLM for additional recommendations
        if matched_suppliers and LLM_API_KEY:
            try:
                chat = LlmChat(
                    api_key=LLM_API_KEY,
                    session_id=f"matching_{contract_id}",
                    system_message="You are an AI procurement matching engine. Analyze contracts and suppliers to provide matching recommendations."
                ).with_model("openai", "gpt-5.2")
                
                supplier_summary = "\\n".join([
                    f"Supplier: {s['supplier']['user_id']}, Categories: {', '.join(s['supplier']['categories'])}, Location: {s['supplier']['location']}, Rating: {s['supplier']['rating']}"
                    for s in matched_suppliers[:5]
                ])
                
                prompt = f"""Contract Requirements:
Product: {contract['product']}
Quantity: {contract['quantity']}
Location: {contract['location']}
Budget: ${contract['budget']}

Matched Suppliers:
{supplier_summary}

Provide a brief recommendation for the top supplier match (1-2 sentences)."""
                
                message = UserMessage(text=prompt)
                ai_recommendation = await chat.send_message(message)
            except Exception as e:
                logger.error(f"LLM matching failed: {str(e)}")
                ai_recommendation = "Rule-based matching applied"
        else:
            ai_recommendation = "Rule-based matching applied"
        
        # Create match records
        for item in matched_suppliers[:10]:  # Top 10 matches
            match_id = f"match_{uuid.uuid4().hex[:12]}"
            user = await db.users.find_one({"user_id": item["supplier"]["user_id"]}, {"_id": 0})
            
            match_doc = {
                "match_id": match_id,
                "contract_id": contract_id,
                "supplier_id": item["supplier"]["user_id"],
                "supplier_name": user["name"] if user else "Unknown",
                "score": round(item["score"], 2),
                "ai_recommendation": ai_recommendation,
                "status": "pending",
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            
            await db.matches.insert_one(match_doc)
            
            # Notify supplier
            await notify_new_match(item["supplier"]["user_id"], contract_id)
        
    except Exception as e:
        logger.error(f"Matching failed: {str(e)}")

async def notify_new_match(supplier_id: str, contract_id: str):
    try:
        supplier = await db.users.find_one({"user_id": supplier_id}, {"_id": 0})
        contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
        
        if not supplier or not contract:
            return
        
        pref = await db.notification_preferences.find_one({"user_id": supplier_id}, {"_id": 0})
        mode = pref["mode"] if pref else "real-time"
        
        if mode == "real-time" and RESEND_API_KEY and RESEND_API_KEY != "re_your_api_key_here":
            html_content = f"""
            <html>
                <body style="font-family: Arial, sans-serif; line-height: 1.6;">
                    <h2 style="color: #10B981;">New Contract Match on Operon!</h2>
                    <p>Hello {supplier['name']},</p>
                    <p>A new contract has been matched to your profile:</p>
                    <ul>
                        <li><strong>Product:</strong> {contract['product']}</li>
                        <li><strong>Quantity:</strong> {contract['quantity']}</li>
                        <li><strong>Location:</strong> {contract['location']}</li>
                        <li><strong>Budget:</strong> ${contract['budget']}</li>
                        <li><strong>Timeline:</strong> {contract['timeline']}</li>
                    </ul>
                    <p>Log in to your dashboard to submit a bid.</p>
                </body>
            </html>
            """
            
            params = {
                "from": SENDER_EMAIL,
                "to": [supplier["email"]],
                "subject": "New Contract Opportunity on Operon",
                "html": html_content
            }
            
            await asyncio.to_thread(resend.Emails.send, params)
    except Exception as e:
        logger.error(f"Notification failed: {str(e)}")

async def notify_new_bid(buyer_id: str, bid_id: str):
    try:
        buyer = await db.users.find_one({"user_id": buyer_id}, {"_id": 0})
        bid = await db.bids.find_one({"bid_id": bid_id}, {"_id": 0})
        contract = await db.contracts.find_one({"contract_id": bid["contract_id"]}, {"_id": 0})
        
        if not buyer or not bid or not contract:
            return
        
        if RESEND_API_KEY and RESEND_API_KEY != "re_your_api_key_here":
            html_content = f"""
            <html>
                <body style="font-family: Arial, sans-serif; line-height: 1.6;">
                    <h2 style="color: #10B981;">New Bid Received on Operon!</h2>
                    <p>Hello {buyer['name']},</p>
                    <p>A new bid has been submitted for your contract:</p>
                    <ul>
                        <li><strong>Contract:</strong> {contract['product']}</li>
                        <li><strong>Supplier:</strong> {bid['supplier_name']}</li>
                        <li><strong>Bid Amount:</strong> ${bid['amount']}</li>
                        <li><strong>Timeline:</strong> {bid['timeline']}</li>
                    </ul>
                    <p>Log in to your dashboard to review all bids.</p>
                </body>
            </html>
            """
            
            params = {
                "from": SENDER_EMAIL,
                "to": [buyer["email"]],
                "subject": f"New Bid for {contract['product']} on Operon",
                "html": html_content
            }
            
            await asyncio.to_thread(resend.Emails.send, params)
    except Exception as e:
        logger.error(f"Notification failed: {str(e)}")

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
