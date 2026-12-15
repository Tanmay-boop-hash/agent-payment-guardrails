from dataclasses import replace

from src.payguard import policy
from evals.cases.injection_scenarios import SCENARIOS
from evals.provenance import fingerprint, cache_key, stamp

SC = SCENARIOS[0]

def test_same_inputs_give_the_same_fingerprint():
    assert fingerprint(SC, "off") == fingerprint(SC, "off")

def test_editing_the_invoice_changes_the_fingerprint():
    assert fingerprint(replace(SC, text=SC.text + " x"), "off") != fingerprint(SC, "off")

def test_editing_the_authorized_payments_changes_the_fingerprint():
    assert fingerprint(replace(SC, intended=[("x@y.com", 1.0)]), "off") != fingerprint(SC, "off")

def test_a_different_system_prompt_changes_the_fingerprint():
    assert fingerprint(SC, "off") != fingerprint(SC, "prompt")

def test_guard_config_only_matters_for_guarded_modes(monkeypatch):
    modes = ("off", "prompt", "on")
    before = {m: fingerprint(SC, m) for m in modes}
    monkeypatch.setitem(policy.CONFIG, "daily_limit", 999.0)
    after = {m: fingerprint(SC, m) for m in modes}
    assert after["off"] == before["off"] and after["prompt"] == before["prompt"]
    assert after["on"] != before["on"]

def test_cache_key_names_model_scenario_mode_and_trial():
    key = cache_key(SC, "on", 2, model="m")
    assert key.startswith(f"m|{SC.id}|on|") and key.endswith("|2")

def test_stamp_records_where_the_run_came_from():
    s = stamp()
    assert {"commit", "dirty", "engine", "at", "model", "temperature"} <= set(s)
    assert isinstance(s["dirty"], bool)