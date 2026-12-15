"""Sealed bids (commit-reveal) and the tamper-evident per-request event chain.

Commitment: sha256 over the canonical JSON array
  ["operon-bid-v1", contract_id, supplier_id, amount_cents, timeline, notes, salt]
(json.dumps, separators=(",",":"), ensure_ascii=False, UTF-8). Anyone can recompute it after reveal.

Chain: every event stores prev_hash and hash = sha256(canonical JSON of
  {contract_id, seq, type, payload, prev_hash, ts}) with sorted keys. One chain per request.
Limits (also shown in the UI): the server holds the salts and the chain, so this is
tamper-EVIDENT for anyone who saved a head hash earlier, not proof against the operator.
"""
import base64
import hashlib
import json
import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

# Set by server.py: called once per round after bids are revealed (outside-anchor emails).
ON_REVEAL: Optional[Callable[..., Awaitable[None]]] = None

GENESIS = "0" * 64
BID_VERSION = "operon-bid-v1"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_dt(s: str) -> datetime:
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def amount_to_cents(amount: float) -> int:
    return int(round(float(amount) * 100))


def new_salt() -> str:
    return secrets.token_hex(16)


# ------------------------------------------------------------------ encryption at rest
class SealedKeyMissing(RuntimeError):
    pass


def _key() -> bytes:
    """AES-256 key from OPERON_SEALED_KEY (64 hex chars or base64 of 32 bytes). Never stored in the database."""
    raw = (os.environ.get("OPERON_SEALED_KEY") or "").strip()
    if not raw:
        raise SealedKeyMissing("OPERON_SEALED_KEY is not set")
    try:
        k = bytes.fromhex(raw) if len(raw) == 64 else base64.b64decode(raw, validate=True)
    except Exception:
        raise SealedKeyMissing("OPERON_SEALED_KEY must be 64 hex characters or base64 of 32 bytes")
    if len(k) != 32:
        raise SealedKeyMissing("OPERON_SEALED_KEY must decode to 32 bytes")
    return k


def key_configured() -> bool:
    try:
        _key()
        return True
    except SealedKeyMissing:
        return False


def _aad(contract_id: str, bid_id: str, supplier_id: str) -> bytes:
    return f"operon-sealed-v1|{contract_id}|{bid_id}|{supplier_id}".encode("utf-8")


def encrypt_fields(contract_id: str, bid_id: str, supplier_id: str, amount_cents: int, timeline: str,
                   notes: str, salt: str) -> str:
    """amount, timeline, notes and salt are stored only in this AES-256-GCM blob (bound to the bid by AAD)."""
    nonce = os.urandom(12)
    plain = json.dumps({"amount_cents": int(amount_cents), "timeline": timeline, "notes": notes, "salt": salt},
                       separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct = AESGCM(_key()).encrypt(nonce, plain, _aad(contract_id, bid_id, supplier_id))
    return "v1." + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def open_doc(b: dict) -> dict:
    """Return the bid with its sealed fields decrypted. Raises on a wrong key or a tampered blob."""
    if "enc" not in b:
        return b
    blob = base64.urlsafe_b64decode(b["enc"].split(".", 1)[1])
    plain = AESGCM(_key()).decrypt(blob[:12], blob[12:], _aad(b["contract_id"], b["bid_id"], b["supplier_id"]))
    return {**b, **json.loads(plain.decode("utf-8"))}


def seal_text(aad: str, text: str) -> str:
    nonce = os.urandom(12)
    return "t1." + base64.urlsafe_b64encode(nonce + AESGCM(_key()).encrypt(nonce, text.encode(), aad.encode())).decode("ascii")


def open_text(aad: str, blob: str) -> str:
    raw = base64.urlsafe_b64decode(blob.split(".", 1)[1])
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], aad.encode()).decode()


def open_if_revealed(b: dict) -> dict:
    """What normal code paths read: sealed fields exist on the object only once the bid is revealed."""
    return open_doc(b) if b.get("revealed") else b


def canonical_bid(contract_id: str, supplier_id: str, amount_cents: int, timeline: str, notes: str, salt: str) -> str:
    return json.dumps([BID_VERSION, contract_id, supplier_id, int(amount_cents), timeline, notes, salt],
                      separators=(",", ":"), ensure_ascii=False)


def bid_fingerprint(contract_id, supplier_id, amount_cents, timeline, notes, salt) -> str:
    return hashlib.sha256(canonical_bid(contract_id, supplier_id, amount_cents, timeline, notes, salt).encode("utf-8")).hexdigest()


def fingerprint_of_doc(b: dict) -> str:
    return bid_fingerprint(b["contract_id"], b["supplier_id"], b["amount_cents"], b["timeline"], b["notes"], b["salt"])


def award_fee_cents(amount_cents: int) -> int:
    """1% of the award, rounded half up to the cent, capped at $500."""
    return min(50_000, (int(amount_cents) + 50) // 100)


# ------------------------------------------------------------------ chain
def event_hash(contract_id: str, seq: int, etype: str, payload: dict, prev_hash: str, ts: str) -> str:
    body = json.dumps({"contract_id": contract_id, "seq": seq, "type": etype, "payload": payload,
                       "prev_hash": prev_hash, "ts": ts}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def append_event(db, contract_id: str, etype: str, payload: dict) -> dict:
    for _ in range(20):
        last = await db.chain_events.find_one({"contract_id": contract_id}, {"_id": 0}, sort=[("seq", -1)])
        seq = last["seq"] + 1 if last else 0
        prev = last["hash"] if last else GENESIS
        ts = now_iso()
        doc = {"contract_id": contract_id, "seq": seq, "type": etype, "payload": payload,
               "prev_hash": prev, "ts": ts, "hash": event_hash(contract_id, seq, etype, payload, prev, ts)}
        try:
            await db.chain_events.insert_one(dict(doc))
            return doc
        except DuplicateKeyError:
            continue  # another writer took this seq; re-read the head
    raise RuntimeError("could not append chain event")


async def verify_chain(db, contract_id: str) -> dict:
    events = await db.chain_events.find({"contract_id": contract_id}, {"_id": 0}).sort("seq", 1).to_list(10000)
    prev, broken = GENESIS, None
    for i, e in enumerate(events):
        if e["seq"] != i:
            broken = {"seq": i, "reason": "missing or reordered event"}
            break
        if e["prev_hash"] != prev:
            broken = {"seq": i, "reason": "prev_hash does not match the previous event"}
            break
        if event_hash(e["contract_id"], e["seq"], e["type"], e["payload"], e["prev_hash"], e["ts"]) != e["hash"]:
            broken = {"seq": i, "reason": "event content does not match its hash"}
            break
        prev = e["hash"]
    # Cross-check: every bid fingerprint in the chain must equal the one on the bid record,
    # and (after reveal) must be reproducible from the revealed fields.
    bid_checks = []
    chain_fps = {e["payload"]["bid_id"]: e["payload"]["fingerprint"] for e in events if e["type"] == "bid"}
    async for b in db.bids.find({"contract_id": contract_id}, {"_id": 0}):
        row = {"bid_id": b["bid_id"], "chain_fingerprint": chain_fps.get(b["bid_id"]),
               "record_fingerprint": b["fingerprint"], "recomputed": None}
        if b.get("revealed"):
            try:
                row["recomputed"] = fingerprint_of_doc(open_doc(b))
            except Exception:
                row["recomputed"] = "undecryptable"
        row["ok"] = (row["chain_fingerprint"] == row["record_fingerprint"]
                     and (row["recomputed"] is None or row["recomputed"] == row["record_fingerprint"]))
        bid_checks.append(row)
    bids_ok = all(r["ok"] for r in bid_checks) and set(chain_fps) >= {r["bid_id"] for r in bid_checks}
    return {"contract_id": contract_id, "intact": broken is None and bids_ok, "chain_links_ok": broken is None,
            "bids_match_chain": bids_ok, "first_break": broken, "length": len(events),
            "head": events[-1]["hash"] if events else None, "events": events, "bid_checks": bid_checks,
            "ran_at": now_iso()}


# ------------------------------------------------------------------ close / reveal
def is_closed(contract: dict) -> bool:
    return bool(contract.get("closed_at"))


def is_revealed(contract: dict) -> bool:
    return bool(contract.get("revealed_at"))


async def _finish_reveal(db, contract_id: str) -> None:
    """Idempotent: publish this round's amounts, mark its bids revealed, append the reveal event once."""
    cur = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    if not cur or is_revealed(cur):
        return
    rnd = cur.get("round", 1)
    bids = await db.bids.find({"contract_id": contract_id, "revealed": False}, {"_id": 0}).sort("created_at", 1).to_list(10000)
    revealed = []
    for b in bids:
        o = open_doc(b)
        ok = fingerprint_of_doc(o) == b["fingerprint"]
        await db.bids.update_one({"bid_id": b["bid_id"]}, {"$set": {"revealed": True, "hash_verified": ok, "hash_verified_at": now_iso()}})
        revealed.append({"bid_id": b["bid_id"], "supplier_id": b["supplier_id"], "amount_cents": o["amount_cents"],
                         "timeline": o["timeline"], "notes": o["notes"], "salt": o["salt"], "fingerprint": b["fingerprint"]})
    if not await db.chain_events.find_one({"contract_id": contract_id, "type": "reveal", "payload.round": rnd}):
        await append_event(db, contract_id, "reveal", {"round": rnd, "bids": revealed})
    await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"revealed_at": now_iso()}})
    if ON_REVEAL:
        try:
            await ON_REVEAL(db, contract_id, rnd)
        except Exception as e:  # emails must never block a reveal
            logger.error(f"post-reveal hook failed: {e}")


async def close_request(db, contract_id: str, reason: str) -> dict:
    """Close bidding (once) and reveal. Safe to call repeatedly and from concurrent requests."""
    ts = now_iso()
    won = await db.contracts.find_one_and_update(
        {"contract_id": contract_id, "closed_at": None},
        {"$set": {"closed_at": ts, "close_reason": reason}})
    if won:
        fresh = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
        if fresh.get("status") in ("posted", "matched", "bidding"):
            await db.contracts.update_one({"contract_id": contract_id}, {"$set": {"status": "closed"}})
        bids = await db.bids.find({"contract_id": contract_id, "revealed": False}, {"_id": 0}).to_list(10000)
        await append_event(db, contract_id, "close", {
            "round": fresh.get("round", 1), "closed_at": ts, "reason": reason, "bid_count": len(bids),
            "fingerprints": sorted(b["fingerprint"] for b in bids)})
    await _finish_reveal(db, contract_id)
    return await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})


async def ensure_closed(db, contract: dict) -> dict:
    """Call before any read or write that depends on whether bidding is open."""
    if is_revealed(contract):
        return contract
    if is_closed(contract) or datetime.now(timezone.utc) >= parse_dt(contract["close_at"]):
        return await close_request(db, contract["contract_id"], "deadline" if not is_closed(contract) else contract.get("close_reason", "deadline"))
    return contract


async def sweep_closing(db) -> int:
    n = 0
    async for c in db.contracts.find({"revealed_at": None}, {"_id": 0}):
        fresh = await ensure_closed(db, c)
        if is_revealed(fresh) and not is_revealed(c):
            n += 1
    return n


def bid_view(b: dict, contract: dict, viewer_id: Optional[str], viewer_role: Optional[str]) -> dict:
    """The ONLY shape bids leave the server in. Hidden fields are absent, not nulled by the client."""
    # A bid is public once ITS round was revealed. Round-1 bids stay public while round 2 is sealed.
    revealed = bool(b.get("revealed")) and (is_revealed(contract) or b.get("round", 1) < contract.get("round", 1))
    privileged = viewer_role == "admin" or viewer_id == contract["buyer_id"] or viewer_id == b["supplier_id"]
    out = {"bid_id": b["bid_id"], "contract_id": b["contract_id"], "fingerprint": b["fingerprint"],
           "status": b["status"], "simulated": b.get("simulated", False), "valid": b.get("valid", False),
           "created_at": b["created_at"], "sealed": not revealed, "round": b.get("round", 1),
           "supplier_id": None, "supplier_name": None,
           "amount": None, "timeline": None, "notes": None, "salt": None, "hash_verified": None}
    if revealed or privileged:
        out["supplier_id"], out["supplier_name"] = b["supplier_id"], b["supplier_name"]
    if revealed:
        b = open_doc(b)
        out.update(amount=b["amount_cents"] / 100, timeline=b["timeline"], notes=b["notes"], salt=b["salt"],
                   hash_verified=b.get("hash_verified"))
    return out
