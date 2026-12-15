"""Approved outreach, one-time bid links, opt-outs, round-two notices and outside-anchor emails.

Guarantees implemented here (each has a test):
  * Nothing is sent unless the buyer approved that provider (callers only pass approved ids).
  * At most one email per provider per request and kind/round: a unique index claims the slot BEFORE sending,
    so a crash or a double click cannot send twice. A failed send is not retried automatically.
  * The opt-out list is checked at send time. Opt-outs are per email address and global.
  * Bid links carry a random token; only its SHA-256 is stored (except when the email is shown on screen, where
    the buyer sees the same link a recipient would). One token = one sealed bid.
  * The chain never contains an email address, a token or a name, only provider_ref = sha256(contract:supplier)[:16]
    and the first 16 hex chars of the token hash.
"""
import hashlib
import html as _html
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pymongo.errors import DuplicateKeyError

import mailer
import sealed

logger = logging.getLogger(__name__)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def frontend_url() -> str:
    return os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")


def backend_url() -> str:
    return os.environ.get("BACKEND_PUBLIC_URL", "http://localhost:8001").rstrip("/")


def provider_ref(contract_id: str, supplier_id: str) -> str:
    return hashlib.sha256(f"{contract_id}:{supplier_id}".encode()).hexdigest()[:16]


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def contact_email(db, supplier_id: str) -> Optional[str]:
    """Where a provider can be reached. Seed suppliers have no address unless the demo reset assigned an
    allowlisted inbox to them; signed-up suppliers use their account email."""
    prof = await db.supplier_profiles.find_one({"user_id": supplier_id}, {"_id": 0})
    if prof and prof.get("contact_email"):
        return prof["contact_email"]
    u = await db.users.find_one({"user_id": supplier_id}, {"_id": 0})
    if u and not u.get("seeded") and u.get("email"):
        return u["email"]
    return None


async def is_opted_out(db, email: str) -> bool:
    return bool(await db.optouts.find_one({"email_hash": mailer.email_hash(email)}))


def public_request(contract: dict) -> dict:
    """What a provider may be told about a request. Never the buyer's budget."""
    r = contract.get("reach") or {}
    return {"product": contract["product"], "type": contract["type"], "category": contract.get("category"),
            "scope": contract["scope"], "quantity_or_hours": contract["quantity_or_hours"],
            "unit": "hours" if contract["type"] == "service" else "units",
            "timeline": contract["timeline"], "location": contract["location"], "reach": r,
            "round": contract.get("round", 1), "close_at": contract["close_at"]}


# ------------------------------------------------------------------ rendering
def _row(k, v):
    return f"<tr><td style='padding:2px 12px 2px 0;color:#555'>{_html.escape(k)}</td><td>{_html.escape(str(v))}</td></tr>"


MAX_INVITES_PER_REQUEST = 5


def render_email(kind: str, req: dict, bid_link: str, optout_link: str, notice: Optional[dict] = None,
                 buyer_name: str = "a buyer") -> dict:
    """Identical for every recipient except the two links (this is what the round-two test relies on)."""
    unit = req["unit"]
    rows = [("Request", req["product"]), ("Type", req["type"]), ("Category", req.get("category") or "any"),
            ("Scope / specs", req["scope"]), (f"Quantity ({unit})", req["quantity_or_hours"]),
            ("Timeline", req["timeline"]), ("Buyer location", req["location"]),
            ("Bidding closes (UTC)", req["close_at"])]
    if kind == "round2":
        subject = f"Best-and-final round: {req['product']}"
        head = "The buyer opened one best-and-final round. Everyone who bid in round 1 got this same information."
        rows += [("Round", 2), ("Round-1 bidders", notice["round1_bidder_count"]),
                 ("Lowest round-1 bid (USD)", f"{notice['round1_best_amount_usd']:,.2f}")]
    else:
        subject = f"Request for quote: {req['product']}"
        head = "A buyer on Operon asked for quotes and chose to contact you."
    body = (f"<p>Hello,</p><p>{head}</p><table>{''.join(_row(k, v) for k, v in rows)}</table>"
            "<p>Your bid is <b>sealed</b>: only a SHA-256 fingerprint is visible to anyone, including the buyer, "
            "until the close time. You can submit <b>one</b> bid with this personal link, without signing up. "
            "Do not forward it.</p>"
            f"<p><a href='{_html.escape(bid_link)}'>Submit your sealed bid</a></p>"
            f"<p style='color:#777;font-size:12px'>Do not want requests like this? "
            f"<a href='{_html.escape(optout_link)}'>Opt out</a>. We will not email this address again.</p>"
            f"<p style='color:#777;font-size:12px'>Sent by Operon ({_html.escape(mailer.sender())}) on behalf of "
            f"{_html.escape(buyer_name)}, who chose to contact you about this request. Operon is a procurement platform; "
            "this is not an advertisement and you will get at most one email per request.</p>")
    text = (f"{head}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) +
            f"\n\nYour bid is sealed (only a SHA-256 fingerprint is visible until close). One bid per link, do not forward.\n"
            f"Submit your sealed bid: {bid_link}\n\nOpt out: {optout_link}\n\n"
            f"Sent by Operon ({mailer.sender()}) on behalf of {buyer_name}, who chose to contact you about this request. "
            "Operon is a procurement platform; you get at most one email per request.\n")
    return {"subject": subject, "html": body, "text": text}


# ------------------------------------------------------------------ sending
async def send_outreach(db, contract: dict, supplier_id: str, kind: str = "invite", rnd: int = 1,
                        notice: Optional[dict] = None) -> dict:
    cid = contract["contract_id"]
    ref = provider_ref(cid, supplier_id)
    key = {"contract_id": cid, "supplier_id": supplier_id, "kind": kind, "round": rnd}
    existing = await db.outreach.find_one(key, {"_id": 0})
    if existing:
        return {"supplier_id": supplier_id, "status": "already_contacted", "previous_status": existing["status"]}
    email = await contact_email(db, supplier_id)
    if not email:
        return {"supplier_id": supplier_id, "status": "no_email_on_file"}
    if kind == "invite":
        used = await db.outreach.count_documents({"contract_id": cid, "kind": "invite",
                                                  "status": {"$in": ["sending", "sent", "shown_on_screen", "failed"]}})
        if used >= MAX_INVITES_PER_REQUEST:
            await sealed.append_event(db, cid, "outreach_skipped", {"provider_ref": ref, "kind": kind, "round": rnd, "reason": "cap_reached"})
            return {"supplier_id": supplier_id, "status": "skipped_cap", "cap": MAX_INVITES_PER_REQUEST}
    token, optout_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    doc = {"outreach_id": f"out_{uuid.uuid4().hex[:12]}", **key, "email_hash": mailer.email_hash(email),
           "to_masked": mailer.mask(email), "token_hash": token_hash(token), "token_enc": sealed.seal_text(f"invite|{cid}|{supplier_id}", token) if sealed.key_configured() else None,
           "optout_hash": token_hash(optout_token),
           "status": "sending", "used_at": None, "bid_id": None, "created_at": now()}
    if await is_opted_out(db, email):
        doc["status"] = "skipped_opted_out"
    try:
        await db.outreach.insert_one(dict(doc))        # claims the slot: a second attempt hits the unique index
    except DuplicateKeyError:
        return {"supplier_id": supplier_id, "status": "already_contacted"}
    if doc["status"] == "skipped_opted_out":
        await sealed.append_event(db, cid, "outreach_skipped", {"provider_ref": ref, "kind": kind, "round": rnd, "reason": "opted_out"})
        return {"supplier_id": supplier_id, "status": "skipped_opted_out"}
    bid_link = f"{frontend_url()}/invite/{token}"
    optout_link = f"{backend_url()}/api/outreach/optout/{optout_token}"
    mail = render_email(kind, public_request({**contract, "round": rnd}), bid_link, optout_link, notice,
                        buyer_name=contract.get("buyer_name") or "a buyer")
    res = await mailer.send(email, mail["subject"], mail["html"], mail["text"], headers={
        "List-Unsubscribe": f"<{optout_link}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})
    upd = {"status": res["status"], "sent_at": now(), "message_id": res.get("message_id"), "error": res.get("error")}
    if res["status"] == "shown_on_screen":
        upd["screen_email"] = {"to": email, **mail, "bid_link": bid_link, "optout_link": optout_link}
    await db.outreach.update_one({"outreach_id": doc["outreach_id"]}, {"$set": upd})
    if res["status"] in ("sent", "shown_on_screen"):
        await sealed.append_event(db, cid, "outreach_sent", {
            "provider_ref": ref, "kind": kind, "round": rnd, "mode": res["status"], "message_id": res.get("message_id"),
            "token_ref": doc["token_hash"][:16]})
    else:
        await sealed.append_event(db, cid, "outreach_skipped", {"provider_ref": ref, "kind": kind, "round": rnd, "reason": res["status"]})
    out = {"supplier_id": supplier_id, "status": res["status"]}
    if res["status"] == "shown_on_screen":
        out["email"] = upd["screen_email"]
    return out


async def invite_by_token(db, token: str) -> Optional[dict]:
    return await db.outreach.find_one({"token_hash": token_hash(token)}, {"_id": 0})


async def claim_token(db, doc: dict) -> bool:
    """Atomically mark the one-time token used. False if somebody already used it."""
    won = await db.outreach.find_one_and_update(
        {"outreach_id": doc["outreach_id"], "used_at": None}, {"$set": {"used_at": now()}})
    return bool(won)


async def release_token(db, doc: dict) -> None:
    await db.outreach.update_one({"outreach_id": doc["outreach_id"]}, {"$set": {"used_at": None}})


async def record_optout(db, optout_token: str) -> Optional[dict]:
    doc = await db.outreach.find_one({"optout_hash": token_hash(optout_token)}, {"_id": 0})
    if not doc:
        return None
    first = False
    try:
        await db.optouts.insert_one({"email_hash": doc["email_hash"], "created_at": now(), "source": doc["outreach_id"]})
        first = True
    except DuplicateKeyError:
        pass
    if first:
        seen = set()
        async for o in db.outreach.find({"email_hash": doc["email_hash"]}, {"_id": 0}):
            if o["contract_id"] not in seen:
                seen.add(o["contract_id"])
                await sealed.append_event(db, o["contract_id"], "outreach_optout", {
                    "provider_ref": provider_ref(o["contract_id"], o["supplier_id"])})
    return {"email_hash": doc["email_hash"], "first": first}


# ------------------------------------------------------------------ round two
def build_round_notice(contract: dict, round1: List[dict], new_close_at: str) -> dict:
    """ONE notice for ALL round-1 bidders. Built once, hashed, and the hash goes into the chain."""
    amounts = [b["amount_cents"] / 100 for b in round1]
    notice = {"round": 2, **{k: public_request(contract)[k] for k in
                              ("product", "type", "category", "scope", "quantity_or_hours", "unit", "timeline", "location", "reach")},
              "new_close_at": new_close_at, "round1_bidder_count": len(round1),
              "round1_best_amount_usd": min(amounts) if amounts else 0.0,
              "rules": "One sealed bid per round-1 bidder. Same fingerprint scheme. Bids are revealed at the new close time."}
    notice["notice_hash"] = hashlib.sha256(json.dumps(notice, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return notice


async def notify_round_two(db, contract: dict, notice: dict, bidder_ids: List[str]) -> List[dict]:
    message = (f"Best-and-final round on '{contract['product']}': one sealed bid per round-1 bidder, "
               f"closing {notice['new_close_at']}. Lowest round-1 bid was USD {notice['round1_best_amount_usd']:,.2f}.")
    results = []
    for sid in bidder_ids:
        await db.inbox.insert_one({"inbox_id": f"inbox_{uuid.uuid4().hex[:12]}", "user_id": sid,
                                   "contract_id": contract["contract_id"], "type": "round_two", "read": False,
                                   "created_at": now(), "message": message})
        results.append(await send_outreach(db, contract, sid, kind="round2", rnd=2, notice=notice))
    return results


# ------------------------------------------------------------------ outside anchor
def _anchor_email(contract: dict, rnd: int, anchor: dict, fps: List[dict], own: Optional[dict]) -> dict:
    cid = contract["contract_id"]
    chain_url = f"{frontend_url()}/chain/{cid}"
    api_url = f"{backend_url()}/api/public/requests/{cid}/chain"
    lines = [("Request", contract["product"]), ("Round", rnd), ("Anchor", f"chain event #{anchor['seq']} (reveal)"),
             ("Chain head hash at close", anchor["hash"]), ("Event time (UTC)", anchor["ts"])]
    if own:
        lines += [("Your bid fingerprint (receipt)", own["fingerprint"]), ("Your bid id", own["bid_id"])]
        subject = f"Receipt: your sealed bid on {contract['product']} (round {rnd})"
    else:
        lines += [(f"Fingerprint {i + 1}", f["fingerprint"]) for i, f in enumerate(fps)]
        subject = f"Chain anchor for {contract['product']} (round {rnd}): {len(fps)} bids"
    lines.append(("Chain (recompute it)", chain_url))
    body = ("<p>Keep this email. It is your copy of the chain head at close, stored outside Operon's database. "
            "If the chain later shows a different hash at this event number, the log was altered.</p><table>"
            + "".join(_row(k, v) for k, v in lines) + f"</table><p>JSON: {_html.escape(api_url)}</p>")
    text = "Keep this email: it is your outside copy of the chain head at close.\n\n" + "\n".join(f"{k}: {v}" for k, v in lines) + f"\nJSON: {api_url}\n"
    return {"subject": subject, "html": body, "text": text}


async def send_anchors(db, contract_id: str, rnd: int, retry: bool = False) -> List[dict]:
    contract = await db.contracts.find_one({"contract_id": contract_id}, {"_id": 0})
    anchor = await db.chain_events.find_one({"contract_id": contract_id, "type": "reveal", "payload.round": rnd}, {"_id": 0})
    if not contract or not anchor:
        return []
    bids = await db.bids.find({"contract_id": contract_id, "round": rnd}, {"_id": 0}).sort("created_at", 1).to_list(1000)
    fps = [{"fingerprint": b["fingerprint"]} for b in bids]
    recipients = []
    buyer = await db.users.find_one({"user_id": contract["buyer_id"]}, {"_id": 0})
    if buyer:
        recipients.append(("buyer", buyer["email"], None, True))
    for b in bids:
        if b.get("simulated"):
            continue
        em = await contact_email(db, b["supplier_id"])
        if em:
            recipients.append((b["supplier_id"], em, b, False))
    results = []
    for rkey, email, bid, is_buyer in recipients:
        key = {"contract_id": contract_id, "round": rnd, "recipient": rkey}
        existing = await db.anchors.find_one(key, {"_id": 0})
        if existing and not (retry and existing["status"] == "failed"):
            continue
        doc = {"anchor_id": f"anc_{uuid.uuid4().hex[:12]}", **key, "to_masked": mailer.mask(email),
               "anchor_seq": anchor["seq"], "anchor_hash": anchor["hash"], "created_at": now(), "status": "sending"}
        if existing:
            doc["anchor_id"] = existing["anchor_id"]
        elif not is_buyer and await is_opted_out(db, email):
            doc["status"] = "skipped_opted_out"
        try:
            if not existing:
                await db.anchors.insert_one(dict(doc))
        except DuplicateKeyError:
            continue
        ref = "buyer" if is_buyer else provider_ref(contract_id, rkey)
        if doc["status"] == "skipped_opted_out":
            results.append({"recipient": ref, "status": "skipped_opted_out"})
            continue
        mail = _anchor_email(contract, rnd, anchor, fps, None if is_buyer else bid)
        res = await mailer.send(email, mail["subject"], mail["html"], mail["text"])
        upd = {"status": res["status"], "sent_at": now(), "message_id": res.get("message_id"), "error": res.get("error")}
        if res["status"] == "shown_on_screen":
            upd["screen_email"] = {"to": email, **mail}
        await db.anchors.update_one({"anchor_id": doc["anchor_id"]}, {"$set": upd})
        await sealed.append_event(db, contract_id, "anchor_email", {
            "round": rnd, "recipient": ref, "mode": res["status"], "anchor_seq": anchor["seq"], "anchor_hash": anchor["hash"]})
        results.append({"recipient": ref, "status": res["status"]})
    return results


def invite_link_for(doc: dict) -> Optional[str]:
    """The buyer's copy of the personal bid link (decrypted on demand; the token is never stored in clear)."""
    enc = doc.get("token_enc")
    if not enc or doc.get("kind") != "invite":
        return None
    try:
        aad = "invite|" + doc["contract_id"] + "|" + doc["supplier_id"]
        return f"{frontend_url()}/invite/{sealed.open_text(aad, enc)}"
    except Exception:
        return None
