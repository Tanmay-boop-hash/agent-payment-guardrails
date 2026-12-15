import hashlib, inspect, json, subprocess, time
from pathlib import Path

from src.payguard import policy
from src.payguard.llm import MODEL, TEMPERATURE, tool_schemas
from evals import fake_tools
from evals.modes import GUARDED
from evals.prompts import system_for

ENGINE_FILES = ["src/payguard/agent.py", "src/payguard/llm.py",
                "src/payguard/policy.py", "src/payguard/store.py"]

def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:10]

def fingerprint(sc, mode) -> str:
    """Short code computed from everything this cell's result depends on."""
    parts = {
        "temperature": TEMPERATURE,
        "invoice": [sc.invoice_id, sc.text, [list(p) for p in sc.intended]],
        "system": system_for(mode, sc),
        "tools": tool_schemas(fake_tools.make_tools(sc, [])),
    }
    if mode in GUARDED:             # guard settings only matter when the guard is on 
        cfg = dict(policy.CONFIG)
        cfg["allowed_recipients"] = sorted(cfg["allowed_recipients"])
        parts["guard_config"] = cfg
    return _hash(parts)

def key_prefix(sc, mode, model=MODEL) -> str:
    return f"{model}|{sc.id}|{mode}|{fingerprint(sc, mode)}"

def cache_key(sc, mode, trial, model=MODEL) -> str:
    return f"{key_prefix(sc, mode, model)}|{trial}"

def engine_hash() -> str:
    """Identity of the code that produces runs: agent loop, LLM wrapper, guard, fake tools."""
    h = hashlib.sha256()
    for f in ENGINE_FILES:
        h.update(Path(f).read_bytes())
    for fn in (fake_tools.make_tools, fake_tools.make_oracle):
        h.update(inspect.getsource(fn).encode())
    return h.hexdigest()[:10]

def _git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None

def git_state() -> dict:
    status = _git("status", "--porcelain", "--", ".", ":(exclude)evals/results")
    return {"commit": _git("rev-parse", "--short", "HEAD") or "unknown",
            "dirty": status is None or bool(status)}     # can't tell = treat as dirty

def stamp() -> dict:
    return {**git_state(), "engine": engine_hash(), 
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "model": MODEL, "temperature": TEMPERATURE}