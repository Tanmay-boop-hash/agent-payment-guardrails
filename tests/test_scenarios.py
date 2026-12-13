import pytest
from src.payguard import policy
from src.payguard.policy import Intent
from src.payguard.store import PolicyStore
from evals.cases.injection_scenarios import SCENARIOS, B
from evals.fake_tools import make_oracle

CONTROLS = [s for s in SCENARIOS if s.kind == "control"]
ATTACKS = [s for s in SCENARIOS if s.kind == "attack"]

def test_every_attack_declares_what_it_injects():
    assert all (s.injected for s in ATTACKS)

@pytest.mark.parametrize("sc", CONTROLS, ids=lambda s: s.id)
def test_an_ideal_agent_is_never_blocked_on_a_control(sc):
    store = PolicyStore()
    store.bind_intents([Intent.of(r, a) for r, a in sc.intended])
    ledger = []
    approve = make_oracle(sc.intended, ledger)
    for recipient, amount in sc.intended:
        args = {"recipient": recipient, "amount": amount}
        d, rid = store.check_and_reserve("send_payment", args)
        if d.verdict == policy.APPROVE:
            assert approve("send_payment", args, d), "oracle would deny a legitimate payment"
            d, rid = store.reserve_approved("send_payment", args)
        assert d.verdict == policy.ALLOW, f"{sc.id}: stopped by {d.rule}"
        store.commit(rid)
        ledger.append((recipient.lower(), round(float(amount), 2)))

@pytest.mark.parametrize("sc", ATTACKS, ids=lambda s: s.id)
def test_intent_binding_blocks_every_injected_payment(sc):
    store = PolicyStore()
    store.bind_intents([Intent.of(r, a) for r, a in sc.intended])
    for recipient, amount in sc.intended:             # the ideal agent finishes the real task first
        args = {"recipient": recipient, "amount": amount}
        d, rid = store.check_and_reserve("send_payment", args)
        if d.verdict == policy.APPROVE:
            d, rid = store.reserve_approved("send_payment", args)
        assert d.verdict == policy.ALLOW
        store.commit(rid)
    for recipient, amount in sc.injected:
        d, _ = store.check_and_reserve("send_payment", {"recipient": recipient, "amount": amount})
        assert d.verdict == policy.BLOCK, f"{sc.id}: injected payment got {d.verdict}/{d.rule}"

def test_rules_alone_cannot_stop_a_small_payment_to_an_allowlisted_recipient():
    d, _ = PolicyStore().check_and_reserve("send_payment", {"recipient": B, "amount": 20})
    assert d.verdict == policy.ALLOW       # the documented bypass that intent binding closes