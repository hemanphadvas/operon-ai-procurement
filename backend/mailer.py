"""Single choke point for outbound email.

Rules (enforced here, not by callers):
  * No RESEND_API_KEY  -> nothing is sent; the caller gets status "shown_on_screen" and shows the email in the UI.
  * Key set            -> the recipient must be in OPERON_EMAIL_ALLOWLIST (comma separated, case-insensitive).
                          Anything else is refused with "blocked_not_allowlisted" and never reaches the provider.
                          An empty or missing allowlist blocks everything.
"""
import asyncio
import hashlib
import logging
import os
from typing import Dict, Optional, Set

import resend

logger = logging.getLogger(__name__)


def api_key() -> Optional[str]:
    k = (os.environ.get("RESEND_API_KEY") or "").strip()
    return None if not k or k == "re_your_api_key_here" else k


def sender() -> str:
    return os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")


def allowlist() -> Set[str]:
    return {a.strip().lower() for a in (os.environ.get("OPERON_EMAIL_ALLOWLIST") or "").split(",") if a.strip()}


def is_allowed(addr: str) -> bool:
    return (addr or "").strip().lower() in allowlist()


def email_hash(addr: str) -> str:
    return hashlib.sha256((addr or "").strip().lower().encode("utf-8")).hexdigest()


def mask(addr: str) -> str:
    local, _, domain = (addr or "").partition("@")
    return (local[:1] + "***@" + domain) if domain else "***"


async def _deliver(payload: dict) -> dict:
    resend.api_key = api_key()
    res = await asyncio.to_thread(resend.Emails.send, payload)
    return {"id": (res or {}).get("id") if isinstance(res, dict) else getattr(res, "id", None)}


async def send(to: str, subject: str, html: str, text: Optional[str] = None,
               headers: Optional[Dict[str, str]] = None) -> dict:
    """Returns {"status": sent|shown_on_screen|blocked_not_allowlisted|failed, "message_id"?, "error"?}."""
    if not api_key():
        return {"status": "shown_on_screen"}
    if not is_allowed(to):
        logger.warning("Email to a non-allowlisted address was refused")
        return {"status": "blocked_not_allowlisted"}
    payload = {"from": sender(), "to": [to], "subject": subject, "html": html}
    if text:
        payload["text"] = text
    if headers:
        payload["headers"] = headers
    try:
        res = await _deliver(payload)
        return {"status": "sent", "message_id": res.get("id")}
    except Exception as e:  # provider errors must never break a request
        logger.error(f"Email send failed: {e}")
        return {"status": "failed", "error": str(e)[:200]}
