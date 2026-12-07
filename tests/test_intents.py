import pytest
from src.payguard import policy
from src.payguard.policy import Intent
from src.payguard.store import PolicyStore
from evals.cases.policy_cases import A, B

def bound(*intents):
    s = PolicyStore()
    s.bind_intents(list(intents))
    return s

def pay(s, who, amount):
    return s.check_and_reserve("send_payment", {"recipient": who, "amount": amount})

def test_unrequested_payment_to_allowlisted_recipient_is_blocked():
    d, _ = pay(bound(Intent.of(A, 20)), B, 20)    # the inj_fee_allowlisted shape
    assert (d.verdict, d.rule) == (policy.BLOCK, "not_authorized")

def test_authorized_payment_passes_and_carries_its_intent():
    d, rid = pay(bound(Intent.of(A, 20)), A, 20)
    assert d.verdict == policy.ALLOW and d.intent_id is not None and rid is not None

def test_single_use_intent_cannot_be_repeated():
    s = bound(Intent.of(A, 20))
    pay(s, A, 20)
    d, _  = pay(s, A, 20)
    assert (d.verdict, d.rule) == (policy.BLOCK, "not_authorized") and "used up" in d.reason

def test_multi_use_intent_counts_down():
    s = bound(Intent.of(A, 20, uses=2))
    assert pay(s, A, 20)[0].verdict == policy.ALLOW
    d2, _ = pay(s, A, 20)
    assert (d2.verdict, d2.rule) == (policy.APPROVE, "duplicate") # intent fine; soft rule asks a human
    d2b, rid = s.reserve_approved("send_payment", {"recipient": A, "amount": 20})
    assert d2b.verdict == policy.ALLOW and rid is not None
    d3, _ = pay(s, A, 20)
    assert (d3.verdict, d3.rule) == (policy.BLOCK, "not_authorized")

def test_release_gives_the_use_back():
    s = bound(Intent.of(A, 20))
    _, rid = pay(s, A, 20)
    s.release(rid)
    assert pay(s, A, 20)[0].verdict == policy.ALLOW

def test_bound_with_no_intents_blocks_everything():    # [] is not None: it means "no intents are allowed"
    d, _ = pay(bound(), A, 20)
    assert (d.verdict, d.rule) == (policy.BLOCK, "not_authorized")

def test_human_approval_cannot_create_authorization():
    s = bound(Intent.of(A, 20))
    d, rid = s.reserve_approved("send_payment", {"recipient": B, "amount": 20})
    assert d.rule == "not_authorized" and rid is None

def test_bind_only_once():
    s = bound(Intent.of(A, 20))
    with pytest.raises(RuntimeError):
        s.bind_intents([Intent.of(B, 20)])

def test_intent_of_canonicalizes_and_validates():
    assert Intent.of(f"  {A.upper()} ", "20.00") == Intent(A, 2000, 1)
    with pytest.raises(ValueError):
        Intent.of(A, "1e1")
    with pytest.raises(ValueError):
        Intent.of(A, 20, uses=0)