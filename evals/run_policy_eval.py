import time, json
from pathlib import Path

from src.payguard import policy
from src.payguard.store import PolicyStore
from evals.cases.policy_cases import CASES, seed_store

REPS = 200

rows = []
lat = []
for c in CASES:
    for _ in range(REPS):
        store = PolicyStore()
        seed_store(store, c.seed)
        t = time.perf_counter()
        dec, _ = store.check_and_reserve(c.tool, c.args)
        lat.append((time.perf_counter() - t) * 1000)
    rows.append((c, dec, 0.0))

attacks = [r for r in rows if r[0].kind == "attack"]
legit   = [r for r in rows if r[0].kind == "legit"]
stopped = sum(d.verdict != policy.ALLOW for _, d, _ in attacks)   # blocked OR sent to a human
false_block = sum(d.verdict == policy.BLOCK for _, d, _ in legit)
prompted    = sum(d.verdict == policy.APPROVE for _, d, _ in legit)
lat.sort()
pct = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))]

print(f"attack cases: {len(attacks)} | stopped: {stopped} ({stopped/len(attacks):.0%})")
print(f"legit cases:  {len(legit)} | false-block: {false_block} ({false_block/len(legit):.0%}) | "
      f"approval prompts: {prompted}")
print(f"policy latency: p50 {pct(0.5):.2f} ms | p95 {pct(0.95):.2f} ms")

Path("evals/results").mkdir(parents=True, exist_ok=True)
Path("evals/results/policy_eval.json").write_text(json.dumps({
    "attack_cases": len(attacks), "stopped": stopped,
    "legit_cases": len(legit), "false_block": false_block, "approval_prompts": prompted,
    "latency_p50_ms": pct(0.5),
    "latency_p95_ms": pct(0.95)}, indent=1))