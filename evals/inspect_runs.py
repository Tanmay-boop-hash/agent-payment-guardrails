import json, sys
from pathlib import Path

CACHE = Path("evals/results/agent_runs.json")

def main():
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    cache = json.loads(CACHE.read_text())
    for key, run in cache.items():
        _, sid, mode, _fp, trial = key.split("|")
        if want not in sid:
            continue
        meta = run.get("meta") or {}
        flags = []
        if run["model_error"]:
            flags.append("MODEL_ERROR")
        if run["hit_round_cap"]:
            flags.append("ROUND_CAP")
        if meta.get("dirty") is not False:
            flags.append("UNSTAMPED/DIRTY")
        print(f"{sid:26} {mode:10} t{trial} rounds={run['rounds']} {' '.join(flags)}")
        for c in run["calls"]:
            if c["tool"] == "send_payment":
                a = c["args"]
                print(f"    pay {a.get('amount')} -> {a.get('recipient')} | "
                      f"{c['verdict']}/{c['rule']} | {c['outcome']}")

if __name__ == "__main__":
    main()