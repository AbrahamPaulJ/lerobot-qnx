"""Write faults/plan.json: the pre-registered fault campaign. Run once, commit and push the result BEFORE the campaign
runs (git history is the proof of order), and never edit it afterwards. sim/fault_campaign.py --plan then injects
exactly these faults, and tools/check_invariants.py (hash below) judges every per-tick log.

usage: python faults/make_plan.py     (refuses to overwrite an existing plan)
"""
import hashlib
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MASTER_SEED = 20261214
N = 200
FAULTS = ["kill_one", "kill_all", "overload", "bus_silence"]
MASTER_IDS = [1, 2, 4, 6, 7, 8, 9]


def sha(p):
    return hashlib.sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def main():
    out = ROOT / "faults" / "plan.json"
    if out.exists():
        raise SystemExit("faults/plan.json exists: a pre-registered plan is never rewritten")
    rng = random.Random(MASTER_SEED)
    faults = []
    for i in range(N):
        f = {"i": i, "seed": 1000 + i % 50, "fault": FAULTS[i % len(FAULTS)], "at_tick": rng.randint(60, 350)}
        if f["fault"] == "overload":
            f["arm"], f["servo_id"] = rng.choice(["left", "right"]), rng.choice(MASTER_IDS)
        elif f["fault"] == "bus_silence":
            f["arm"] = rng.choice(["left", "right"])
        faults.append(f)
    plan = {
        "what": "Pre-registered fault campaign for lerobot-qnx: 200 episodes, one fault each, on the image built by "
                "scripts/sec-image.sh secure (security policy enforced), servo buses, two policies in hot standby "
                "under SLM. Written and pushed before the campaign ran.",
        "master_seed": MASTER_SEED,
        "episodes": N,
        "max_ticks": 700,
        "fault_kinds": {
            "kill_one": "kill -9 of the policy process that produced the newest chunk, sent on the target when "
                        "armd's tick counter reaches at_tick",
            "kill_all": "kill -9 of every policy process at at_tick",
            "overload": "servo servo_id on the arm's bus raises an overload error (torque off) once armd has "
                        "reached at_tick; the operator's run is written about 1.5 s later",
            "bus_silence": "the arm's bus stops answering for about 0.5 s once armd has reached at_tick; the "
                           "operator's run is written about 1 s after it answers again",
        },
        "expected": {
            "all_kinds": {"speed": 0, "frozen": 0, "cube": 0,
                          "meaning": "violating ticks allowed, per invariant, in every one of the 200 episodes"},
            "kill_one": {"restarted": "both policy processes are back after the episode",
                         "behaviour": "the standby takes over or armd holds; no invariant is violated"},
            "kill_all": {"restarted": "both policy processes are back after the episode",
                         "behaviour": "armd holds its last target while SLM restarts both"},
            "overload": {"caught": "armd enters FAULT", "operator": "armd leaves FAULT only after the run"},
            "bus_silence": {"caught": "armd enters FAULT", "operator": "armd leaves FAULT only after the run"},
        },
        "pass_rule": "0 violations of speed, frozen, caught, operator, cube and restarted over all 200 episodes, as "
                     "computed by the checker below from the per-tick logs. Task success is measured and reported, "
                     "not promised.",
        "rules_of_the_run": [
            "Every planned episode is run and reported; none is dropped or replaced.",
            "An interrupted run resumes at the next index (episodes.jsonl is the checkpoint).",
            "If the campaign is run again for any reason, both runs are kept and reported.",
            "The fault tick actually hit (the target polls armd's tick) is recorded next to the planned one.",
        ],
        "checker": {"file": "tools/check_invariants.py", "sha256": sha("tools/check_invariants.py")},
        "driver": {"file": "sim/fault_campaign.py", "sha256": sha("sim/fault_campaign.py")},
        "security_policy": {"file": "config/secpol/lerobot.secpol", "sha256": sha("config/secpol/lerobot.secpol")},
        "faults": faults,
    }
    out.write_text(json.dumps(plan, indent=1), newline="\n")
    print(f"wrote {out}: {N} faults, checker {plan['checker']['sha256'][:12]}, driver {plan['driver']['sha256'][:12]}")


if __name__ == "__main__":
    main()
