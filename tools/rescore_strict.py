"""Rescore QNX episode batches with the host's strict rule: success only if reward 4 is reached within the first
400 ticks (sim/aloha_sim.py MAX_STEPS), read from the robot simulator's per-tick logs (results/episodes/*.npz).

Why: sim/run_episodes.py polls armd's status page over ssh (~0.5-1 s per poll), so it stops an episode at tick
400 to ~540 and counts a success seen in that overshoot. The host reference (sim/eval_host.py) stops at 400.

Each run in a batch JSON is matched to the per-tick log with the same seed written during that batch (by file
time). A match is accepted only if the log agrees with what run_episodes saw: reward 4 reached by the tick at
which it stopped watching, exactly when it reported success. Unmatched runs are reported, never guessed.

usage: python tools/rescore_strict.py results/qnx_bus_50.json [...] [--write]
  --write adds "strict_success" (and per-run "strict") to each JSON, keeping the original fields.
"""
import argparse
import glob
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MAX_TICKS = 400


def logs_by_seed():
    out = {}
    for f in glob.glob(str(ROOT / "results" / "episodes" / "*.npz")):
        try:
            d = np.load(f, allow_pickle=True)
            seed = int(d["seed"]) if d["seed"].shape == () and d["seed"] is not None else None
        except Exception:
            continue
        if seed is None:
            continue
        out.setdefault(seed, []).append((os.path.getmtime(f), f))
    return out


def first_success_tick(d):
    r, t = d["reward"], d["tick"]
    hit = np.nonzero(r >= 4)[0]
    return int(t[hit[0]]) if len(hit) else None


def rescore(path, logs, write):
    q = json.load(open(path))
    runs = q["runs"]
    end = os.path.getmtime(path)
    # the batch ran for at most ~30 s per episode before its JSON was written; its last log is flushed after
    start = end - 40 * len(runs) - 60
    strict, unmatched = 0, []
    for r in runs:
        cands = sorted(c for c in logs.get(r["seed"], []) if start <= c[0] <= end + 120)
        match = None
        for _, f in cands:
            d = np.load(f, allow_pickle=True)
            s = first_success_tick(d)
            seen = s is not None and s <= r["tick"]
            if seen == bool(r["success"]) and int(d["tick"][-1]) + 1 >= min(r["tick"], MAX_TICKS):
                match = (f, s)
        if match is None:
            # no log, but the outcome is certain without one: a fail seen at tick >= 400, or a success seen by 400
            if not r["success"] and r["tick"] >= MAX_TICKS or r["success"] and r["tick"] <= MAX_TICKS:
                r["strict"] = bool(r["success"])
                r["strict_log"] = None
                strict += r["strict"]
                continue
            unmatched.append(r["seed"])
            r["strict"] = None
            continue
        ok = match[1] is not None and match[1] < MAX_TICKS
        r["strict"] = ok
        r["strict_log"] = os.path.relpath(match[0], ROOT).replace("\\", "/")
        r["first_success_tick"] = match[1]
        strict += ok
    print(f"{os.path.relpath(path, ROOT)}: reported {q['success']}/{len(runs)}, strict (reward 4 before tick "
          f"{MAX_TICKS}) {strict}/{len(runs) - len(unmatched)}" + (f", unmatched seeds {unmatched}" if unmatched else ""))
    for r in runs:
        if r["success"] and r.get("strict") is False:
            print(f"  seed {r['seed']}: success at tick {r['first_success_tick']}, after the 400-tick limit")
    if write and not unmatched:
        q["strict_success"] = strict
        q["strict_rule"] = f"reward 4 within the first {MAX_TICKS} ticks, from the per-tick log (tools/rescore_strict.py)"
        Path(path).write_text(json.dumps(q, indent=1))
    elif write:
        print("  not written: some runs have no matching log")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    logs = logs_by_seed()
    for f in a.files:
        rescore(f, logs, a.write)


if __name__ == "__main__":
    main()
