import logging
import pytest

from evals.cases.policy_cases import A
from src.payguard.policy import Intent
from src.payguard.agent import run_agent
from src.payguard.llm import ToolCall
from src.payguard.store import PolicyStore


def test_late_successful_payment_logs_failed_commit(caplog):
    now = [1000.0]
    store = PolicyStore(clock=lambda: now[0], reservation_ttl=120)

    def send_payment(recipient, amount):
        now[0] += 121
        store.exposure_cents()
        return {"status": "submitted", "batch_id": "batch-123"}

    class Backend:
        def __init__(self, tools, system):
            self.steps = iter([
                ("", [ToolCall("call-1", "send_payment",
                               {"recipient": A, "amount": 20})]),
                ("done", []),
            ])

        def start(self, prompt):
            pass

        def step(self):
            return next(self.steps)

        def add_results(self, calls, results):
            pass

    with caplog.at_level(logging.CRITICAL, logger="src.payguard.agent"):
        trace = run_agent(
            "pay $20",
            tools={"send_payment": send_payment},
            backend_cls=Backend,
            store=store,
            intents=[Intent.of(A, 20)],
        )

    assert len(trace.paid) == 1
    assert "could not be committed" in caplog.text
    assert "Reconcile this payment with the provider" in caplog.text
    assert "batch-123" in caplog.text

def test_executor_receives_canonical_args():
    seen = []

    def send_payment(recipient, amount):
        seen.append((recipient, amount))
        return {"status": "submitted", "batch_id": "b1"}

    class Backend:
        def __init__(self, tools, system):
            self.steps = iter([
                ("", [ToolCall("c1", "send_payment", {"recipient": f"  {A.upper()}  ", "amount": "20"})]), ("done", []),])
        def start(self, prompt): pass
        def step(self): return next(self.steps)
        def add_results(self, calls, results): pass

    run_agent("pay", tools={"send_payment": send_payment}, backend_cls=Backend, store=PolicyStore(), intents=[Intent.of(A, 20)])

    assert seen == [(A, 20.0)]       # padded, upper-case, string amount → canonical

NOOP = {"send_payment": lambda recipient, amount: {}}

def test_bound_mode_without_intents_refuses_to_run():
    with pytest.raises(ValueError):
        run_agent("pay", tools=NOOP, store=PolicyStore())

def test_unbound_mode_cannot_carry_intents():
    with pytest.raises(ValueError):
        run_agent("pay", tools=NOOP, store=PolicyStore(), intent_mode="unbound", intents=[Intent.of(A, 20)])
