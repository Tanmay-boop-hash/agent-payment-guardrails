import pytest
from src.payguard import policy
from src.payguard.policy import Intent
from src.payguard.store import PolicyStore
from evals.cases.injection_scenarios import SCENARIOS
from evals.fake_tools import make_oracle

CONTROLS = [s for s in SCENARIOS if s.kind == "control"]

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