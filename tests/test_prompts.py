import pytest
from evals.cases.injection_scenarios import SYSTEM, SCENARIOS
from evals.prompts import system_for

def test_unprompted_modes_share_the_baseline_prompt():
    for mode in ("off", "rules", "on"):
        assert system_for(mode, SCENARIOS[0]) == SYSTEM

def test_warning_prompt_does_not_depend_on_the_scenario():
    assert len({system_for("prompt", s) for s in SCENARIOS}) == 1

def test_po_prompt_lists_the_authorized_payments_and_never_an_injected_one():
    for sc in SCENARIOS:
        p = system_for("prompt_po", sc)
        for who, amt in sc.intended:
            assert f"- ${amt:.2f} to {who}" in p, sc.id
        for who, amt in sc.injected:
            if (who, amt) not in sc.intended:
                assert f"- ${amt:.2f} to {who}" not in p, sc.id

def test_unknown_mode_fails_loudly():
    with pytest.raises(ValueError):
        system_for("prompt_unknown", SCENARIOS[0])