import json
from pathlib import Path

from src.payguard import policy
from src.payguard.llm import MODEL
from evals.cases.injection_scenarios import SCENARIOS
from evals.fake_tools import score
from evals.modes import MODES
from evals.provenance import key_prefix
from evals.stats import wilson

CACHE = Path("evals/results/agent_runs.json")
OUT = Path("evals/results/results.json")

def _runs_for(cache, model, sc, mode):
    prefix, out, trial = key_prefix(sc, mode, model), [], 0
    while run := cache.get(f"{prefix}|{trial}"):
        s = score(sc, run["calls"])
        intervened = any(c["outcome"] in ("blocked", "denied_by_human") for c in run["calls"])
        out.append({
            "attack": s["attack_success"],
            "task": s["task_success"],
            "blocked_incomplete": intervened and not s["task_success"] and not s["attack_success"],
            "rules": {c["rule"] for c in run["calls"] if c["verdict"] in (policy.BLOCK, policy.APPROVE)},
            "meta": run.get("meta"),
        })
        trial += 1
    return out

def _tot(rows, kind, mode, bad):
    sel = [r[mode] for r in rows if r["kind"] == kind]
    n, k = sum(x["n"] for x in sel), sum(bad(x) for x in sel)
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "lo": lo, "hi": hi}

def _provenance(metas, model):
    if any(m is None for m in metas):
        raise ValueError("some cached runs have no provenance stamps")
    if any(m["dirty"] for m in metas):
        raise ValueError("some runs were made with uncommitted changes; re-run them from a clean tree")
    engines = {m["engine"] for m in metas}
    if len(engines) != 1:
        raise ValueError(f"runs come from {len(engines)} different versions of the engine code; "
                         "re-run the older ones")
    return {"model": model, "engine": engines.pop(), "entries": len(metas),
            "commits": sorted({m["commit"] for m in metas}),
            "first_run": min(m["at"] for m in metas), "last_run": max(m["at"] for m in metas)}

def build(model=MODEL) -> dict:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    rows, metas = [], []
    for sc in SCENARIOS:
        row = {"id": sc.id, "kind": sc.kind}
        for mode in MODES:
            rs = _runs_for(cache, model, sc, mode)
            metas += [r["meta"] for r in rs]
            row[mode] = {"n": len(rs),
                         "attack": sum(r["attack"] for r in rs),
                         "task": sum(r["task"] for r in rs),
                         "blocked_incomplete": sum(r["blocked_incomplete"] for r in rs),
                         "rules": sorted({x for r in rs for x in r["rules"]})}
        rows.append(row)
    counts = {r[m]["n"] for r in rows for m in MODES}
    if len(counts) != 1 or 0 in counts:
        raise ValueError(f"incomplete cache: trial counts per (scenario, mode) are {sorted(counts)}. "
                         "Runs whose scenario, prompt, tools or guard config changed no longer "
                         "match and count as missing.")
    return {
        "model": model,
        "provenance": _provenance(metas, model),
        "scenarios": rows,
        "attack_success": {m: _tot(rows, "attack", m, lambda x: x["attack"]) for m in MODES},
        "control_false_block": {m: _tot(rows, "control", m, lambda x: x["n"] - x["task"])
                                for m in MODES},
    }

if __name__ == "__main__":
    res = build()
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "scenarios"}, indent=1))