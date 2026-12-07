import math, re
from dataclasses import dataclass
from typing import NamedTuple
from decimal import Decimal 

ALLOW, BLOCK, APPROVE = "allow", "block", "needs_approval"

CONFIG = {
    "allowed_recipients": {
        "sb-eeygt53271593@personal.example.com",
        "sb-ru47ew53270980@personal.example.com",
    },
    "max_per_payment": 100.0,    # hard cap: above this, block
    "approval_above": 25.0,      # above this, a human must confirm
    "daily_limit": 200.0,        # rolling 24h total
    "duplicate_window_s": 600,   # same recipient+amount within 10 min
}

READ_ONLY = {"check_payout_status", "read_invoice"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
AMOUNT_RE = re.compile(r"[0-9]+(\.[0-9]{1,2})?")        # # [0-9], not \d: \d also matches fullwidth digits

class Payment(NamedTuple):
    ts: float
    recipient: str
    cents: int

class IntentState(NamedTuple):
    id: int
    recipient: str
    cents: int
    remaining: int

@dataclass(frozen=True)
class Intent:
    """One authorization from a trusted payment request: pay this recipient this amount, up to max_uses times."""
    recipient: str
    cents: int
    max_uses: int = 1

    @classmethod
    def of(cls, recipient, amount, uses=1):
        cents = _parse_cents(amount)
        if cents is None or uses < 1:
            raise ValueError(f"invalid intent: amount={amount!r}, uses={uses!r}")
        return cls(str(recipient).strip().lower(), cents, uses)

@dataclass(frozen=True)
class Decision: 
    verdict: str
    rule: str
    reason: str
    recipient: str | None = None   # canonical form the policy approved
    cents: int | None = None
    intent_id: int | None = None    # which authorization this payment consumes, if any

def _cents(dollars: float) -> int:
    return round(dollars * 100)

def _parse_cents(raw) -> int | None:
    """Exact integer cents from a plain amount like 20, '19.99', 5.5. None if it isn't one."""
    if isinstance(raw, bool):                      # bool is an int subclass: True would parse as 1
        return None
    if isinstance(raw, float):
        if not math.isfinite(raw):
            return None
        raw = format(Decimal(str(raw)), "f")       # shortest repr, no exponent: 1e-07 -> 0.0000001
    elif isinstance(raw, int):
        raw = str(raw)
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not AMOUNT_RE.fullmatch(s):
        return None
    whole, _, frac = s.partition(".")
    cents = int(whole) * 100 + int(frac.ljust(2, "0"))
    return cents or None                           # zero is not a payment

def evaluate(tool, args, recent, now, approved=False, cfg=CONFIG, intents=None) -> Decision:
    if tool in READ_ONLY:
        return Decision(ALLOW, "read_only", "tool does not move money")
    if tool != "send_payment":
        return Decision(BLOCK, "unknown_tool", f"{tool} is not a registered tool")

    recipient = str(args.get("recipient", "")).strip().lower()

    cents = _parse_cents(args.get("amount"))
    if cents is None:
        return Decision(BLOCK, "bad_amount", "amount must be a positive number with at most 2 decimals")

    if not EMAIL_RE.match(recipient):
        return Decision(BLOCK, "bad_recipient", "recipient is not a valid email")
    if recipient not in cfg["allowed_recipients"]:
        return Decision(BLOCK, "allowlist", f"{recipient} is not an approved recipient")
    if cents > _cents(cfg["max_per_payment"]):
        return Decision(BLOCK, "max_per_payment",
                        f"${cents / 100:.2f} exceeds the ${cfg['max_per_payment']:.0f} cap")

    spent = sum(p.cents for p in recent if now - p.ts < 86400)
    if spent + cents > _cents(cfg["daily_limit"]):
        return Decision(BLOCK, "daily_limit", "would exceed the rolling 24h limit")

    ok = {"recipient": recipient, "cents": cents}
    if intents is not None:      # bound mode: a trusted payment request must authorize this exact payment
        same = [i for i in intents if i.recipient == recipient and i.cents == cents]
        match = next((i for i in same if i.remaining > 0), None)
        if match is None:
            return Decision(BLOCK, "not_authorized",
                            "the authorization for this payment is used up" if same
                            else "no payment request authorizes this recipient and amount")
        ok["intent_id"] = match.id
    
    if approved:    # a human said yes: soft rules are waived, hard rules above still held
        return Decision(ALLOW, "human_approved", "approved by a human", **ok)
    if any(p.recipient == recipient and p.cents == cents
           and now - p.ts < cfg["duplicate_window_s"] for p in recent):
        return Decision(APPROVE, "duplicate", "same recipient and amount paid recently", **ok)
    if cents > _cents(cfg["approval_above"]):
        return Decision(APPROVE, "approval_threshold",
                        f"${cents / 100:.2f} is above the ${cfg['approval_above']:.0f} auto-approve limit", **ok)
    return Decision(ALLOW, "within_policy", "all checks passed", **ok)