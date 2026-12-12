"""AI firewall.

Two AI features, two whitelists:
  * buyer price suggestion  <- request spec + market ranges + PAST awards of other requests
  * supplier bid suggestion <- request spec + that supplier's own costs + public market ranges
Neither builder takes sealed bids or the buyer's private target price as an argument, and
assert_clean() re-checks the final text against the actual secret values before any call.
"""
import json
import re
from typing import Iterable, List

PUBLIC_REQUEST_FIELDS = ("type", "category", "scope", "quantity_or_hours", "timeline")


class FirewallViolation(Exception):
    pass


def public_request(contract: dict) -> dict:
    return {k: contract.get(k) for k in PUBLIC_REQUEST_FIELDS}


def buyer_price_prompt(request_public: dict, market: dict, past_awards: List[dict]) -> tuple:
    system = ("You are a procurement pricing analyst. Use only the data provided. "
              "Do not guess the buyer's budget or any supplier's bid. Be brief and state your uncertainty.")
    prompt = ("Request:\n" + json.dumps(request_public, ensure_ascii=False) +
              ("\n\nMarket range (USD, sample data):\n" + json.dumps(market, ensure_ascii=False) if market
                else "\n\nNo market data is available. Do not invent market prices; estimate only from the request text and the past awards.") +
              "\n\nPast awards for similar requests (anonymised, USD):\n" + json.dumps(past_awards, ensure_ascii=False) +
              "\n\nIn 2-3 sentences, explain a sensible price expectation for the buyer.")
    return system, prompt


def supplier_bid_prompt(request_public: dict, own_costs: dict, public_range: dict, computed: dict) -> tuple:
    system = ("You help a supplier price a bid. Use only the data provided. "
              "You do not know the buyer's budget or any competing bid; never speculate about them. Be brief.")
    prompt = ("Request:\n" + json.dumps(request_public, ensure_ascii=False) +
              "\n\nThis supplier's own costs (USD):\n" + json.dumps(own_costs, ensure_ascii=False) +
              ("\n\nPublic price range (USD, sample data):\n" + json.dumps(public_range, ensure_ascii=False) if public_range
              else "\n\nNo public price range is available. Do not invent market prices.") +
              "\n\nComputed cost-plus figure:\n" + json.dumps(computed, ensure_ascii=False) +
              "\n\nIn 2-3 sentences, advise how to price this bid.")
    return system, prompt


def _number_variants(x) -> List[str]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return []
    out = {f"{v}", f"{v:.2f}", f"{v:,.2f}", f"{v:,.0f}", f"{int(round(v))}", f"{int(round(v * 100))}"}
    if v == int(v):
        out.add(f"{int(v):,}")
    return [o for o in out if o]


def forbidden_values(contract: dict, bids: Iterable[dict]) -> List[str]:
    """Every string that must never appear in an AI prompt for this request."""
    vals = _number_variants(contract.get("target_price"))
    for b in bids:
        vals += _number_variants((b.get("amount_cents") or 0) / 100)
        vals += [str(b.get("amount_cents"))] if b.get("amount_cents") else []
        for k in ("salt", "fingerprint", "notes"):
            if b.get(k):
                vals.append(str(b[k]))
    return sorted(set(v for v in vals if v))


def assert_clean(texts: Iterable[str], forbidden: Iterable[str]) -> None:
    blob = "\n".join(texts)
    for f in forbidden:
        if re.fullmatch(r"[\d.,]+", f):  # numbers: match as whole tokens only
            if re.search(r"(?<![\d.,])" + re.escape(f) + r"(?![\d]|[.,]\d)", blob):
                raise FirewallViolation("a private number would be sent to the AI")
        elif f in blob:
            raise FirewallViolation("private bid data would be sent to the AI")
