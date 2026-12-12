"""Single choke point for outbound email.

Providers, in order: Gmail/any SMTP (SMTP_HOST + SMTP_USER + SMTP_PASSWORD), then Resend (RESEND_API_KEY).
With neither, nothing is sent and the caller gets status "shown_on_screen" so the UI shows the email.
Allowlist: OPERON_EMAIL_ALLOWLIST (comma separated, case-insensitive) is enforced ONLY when it is set;
an address outside a set allowlist is refused with "blocked_not_allowlisted" and never reaches a provider.
Every message carries the sender name "Operon" (see sender_header).
"""
import asyncio
import hashlib
import logging
import os
from typing import Dict, Optional, Set

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import resend

logger = logging.getLogger(__name__)


def api_key() -> Optional[str]:
    k = (os.environ.get("RESEND_API_KEY") or "").strip()
    return None if not k or k == "re_your_api_key_here" else k


def smtp_configured() -> bool:
    return all((os.environ.get(k) or "").strip() for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def provider() -> Optional[str]:
    return "smtp" if smtp_configured() else ("resend" if api_key() else None)


def mode() -> str:
    return provider() or "shown_on_screen"


def sender() -> str:
    default = (os.environ.get("SMTP_USER") or "").strip() if smtp_configured() else "onboarding@resend.dev"
    return (os.environ.get("SENDER_EMAIL") or default or "onboarding@resend.dev").strip()


def sender_header() -> str:
    return formataddr(("Operon", sender()))


def allowlist() -> Set[str]:
    return {a.strip().lower() for a in (os.environ.get("OPERON_EMAIL_ALLOWLIST") or "").split(",") if a.strip()}


def is_allowed(addr: str) -> bool:
    """True when no allowlist is set; otherwise only listed addresses."""
    al = allowlist()
    return not al or (addr or "").strip().lower() in al


def email_hash(addr: str) -> str:
    return hashlib.sha256((addr or "").strip().lower().encode("utf-8")).hexdigest()


def mask(addr: str) -> str:
    local, _, domain = (addr or "").partition("@")
    return (local[:1] + "***@" + domain) if domain else "***"


def _smtp_send(payload: dict) -> str:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = payload["from"], payload["to"][0], payload["subject"]
    msg["Message-ID"] = make_msgid(domain=(sender().split("@")[-1] or "operon.local"))
    for k, v in (payload.get("headers") or {}).items():
        msg[k] = v
    msg.set_content(payload.get("text") or "This message needs an HTML-capable mail client.")
    msg.add_alternative(payload["html"], subtype="html")
    host, port = os.environ["SMTP_HOST"].strip(), int(os.environ.get("SMTP_PORT") or "587")
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) as s:
            s.login(os.environ["SMTP_USER"].strip(), os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(os.environ["SMTP_USER"].strip(), os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    return msg["Message-ID"]


async def _deliver(payload: dict) -> dict:
    if provider() == "smtp":
        return {"id": await asyncio.to_thread(_smtp_send, payload)}
    resend.api_key = api_key()
    res = await asyncio.to_thread(resend.Emails.send, payload)
    return {"id": (res or {}).get("id") if isinstance(res, dict) else getattr(res, "id", None)}


async def send(to: str, subject: str, html: str, text: Optional[str] = None,
               headers: Optional[Dict[str, str]] = None) -> dict:
    """Returns {"status": sent|shown_on_screen|blocked_not_allowlisted|failed, "message_id"?, "error"?}."""
    if not provider():
        return {"status": "shown_on_screen"}
    if not is_allowed(to):
        logger.warning("Email to a non-allowlisted address was refused")
        return {"status": "blocked_not_allowlisted"}
    payload = {"from": sender_header(), "to": [to], "subject": subject, "html": html}
    if text:
        payload["text"] = text
    if headers:
        payload["headers"] = headers
    try:
        res = await _deliver(payload)
        return {"status": "sent", "message_id": res.get("id")}
    except Exception as e:  # provider errors must never break a request
        logger.error(f"Email send failed: {type(e).__name__}")   # never log the password or the message
        return {"status": "failed", "error": type(e).__name__ + ": " + str(e)[:150]}
