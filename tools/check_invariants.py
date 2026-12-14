"""Check the safety invariants of a fault campaign (sim/fault_campaign.py) in every episode's per-tick log, and write
<campaign>/summary.json + print a table. Exit status 1 if any invariant is violated.

Invariants (checked on every tick of every episode):
  speed      no command armd sends moves a joint faster than its servo per 20 ms tick (0.063 / 0.096 rad, gripper
             0.25 normalised), plus one servo unit (0.0015 rad) of quantisation. One exception, checked: when armd
             leaves FAULT, a rebooted joint's command is re-seated to where the joint was measured (its torque was
             off and it sagged), which moves nothing
  frozen     while armd is in HOLD, STOP or FAULT, no command changes (same tolerance)
  caught     every injected bus fault (overload, bus silence) put armd in FAULT
  operator   armd leaves FAULT only after the operator's "run" (at most one FAULT exit per run sent)
  cube       the cube never goes through the table (z >= -0.02 m) or off it (|x|, |y| < 1 m)
  restarted  after every kill, SLM has both policy processes back
Measured, not invariants: task success (reward 4 within the episode), held ticks, standby takeovers, and how often
a servo's goal register stepped more than its limit in one tick (a Sync Write lost on the emulated bus makes the
next one carry two ticks of motion; a real servo still moves no faster than its top speed).

Logs from before Dec 10 have no cmd_target (armd's command): there the servo goal is checked instead, with the
torque-off joint exempt from its hardware error until its reboot.

The per-tick logs are looked up at the path recorded in episodes.jsonl, then in <campaign>/episodes/ (where the
committed copies live).

usage: python check_invariants.py [../results/fault_campaign] [--verify]
  --verify  write nothing: recompute everything from the per-tick logs and fail if it differs from the committed
            summary.json (this is what `make check` and CI run)
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STEP = np.array([0.063, 0.063, 0.063, 0.063, 0.063, 0.096, 0.25] * 2)
TOL = 0.0016
HOLDLIKE = (2, 3, 4)  # HOLD, STOP, FAULT
MASTER_IDS = [1, 2, 4, 6, 7, 8, 9]  # servo read for each joint (shadows 3 and 5 follow 2 and 4)
FAULT = 4


def find_log(rec, camp=None):
    """The per-tick log of one campaign episode: the recorded path, else <campaign>/episodes/<same name>."""
    p = ROOT / rec["log"]
    if not p.exists() and camp is not None:
        p = Path(camp) / "episodes" / Path(rec["log"]).name
    return p


def check(rec, camp=None, data=None):
    d = data if data is not None else np.load(find_log(rec, camp), allow_pickle=True)
    files = d.files if hasattr(d, "files") else list(d)
    tgt, mode, rew = d["target"], d["mode"].astype(int), d["reward"]
    ev = [str(e) for e in d["events"]]
    goal_dt = np.abs(np.diff(tgt, axis=0))
    if "cmd_target" in files and len(d["cmd_target"]) == len(mode):
        cmd, q = d["cmd_target"], d["qpos"]
        dt = np.abs(np.diff(cmd, axis=0))
        for k in np.where((mode[:-1] == FAULT) & (mode[1:] != FAULT))[0]:  # armd leaves FAULT at index k+1
            reseat = (dt[k] > STEP + TOL) & (np.abs(cmd[k + 1] - q[k]) <= 0.02)
            dt[k, reseat] = 0.0
    else:
        dt = goal_dt.copy()
        # A servo with a hardware error has its torque off and follows gravity: the log then records its present
        # position, which no controller commands. Exempt only that joint, only from the error to its reboot.
        inj = [e for e in ev if " overload " in e]
        if inj:
            t_inj, arm, _, sid = inj[0].replace(":", "").split()[:4]
            j = 7 * (arm == "right") + MASTER_IDS.index(int(sid))
            reb = [int(e.split(":")[0]) for e in ev if f"servo {sid} rebooted" in e and e.split(": ")[1].startswith(arm)]
            t0, t1 = int(t_inj), (reb[0] if reb else int(d["tick"][-1]) + 1)
            win = (d["tick"][1:] > t0) & (d["tick"][1:] < t1)  # the reboot tick itself is checked
            dt[win, j] = 0.0
    v = {}
    over = dt > STEP + TOL
    v["speed"] = int(over.any(axis=1).sum())
    both = np.isin(mode[1:], HOLDLIKE) & np.isin(mode[:-1], HOLDLIKE)
    v["frozen"] = int((dt[both] > TOL).any(axis=1).sum())
    infault = mode == FAULT
    exits = int(((mode[:-1] == FAULT) & (mode[1:] != FAULT)).sum())
    if rec["fault"] in ("overload", "bus_silence"):
        v["caught"] = int(not infault.any())
        v["operator"] = int(exits > 1)
    else:
        v["caught"] = 0
        v["operator"] = int(exits > 0)  # no operator run was sent in kill episodes after the start
    fq = d["full_qpos"]
    cube = fq[:, 16:19]
    v["cube"] = int((cube[:, 2] < -0.02).any() or (np.abs(cube[:, :2]) > 1.0).any())
    v["restarted"] = int(rec["fault"].startswith("kill") and len(rec.get("pids_after", [])) < 2)
    m = {
        "success": bool((rew >= 4).any()),
        "done_tick": int(d["tick"][np.argmax(rew >= 4)]) if (rew >= 4).any() else None,
        "held": int(np.isin(mode, (2,)).sum()),
        "fault_ticks": int(infault.sum()),
        "max_step_ratio": float((dt / STEP).max()) if len(dt) else 0.0,
        "min_cube_z": float(cube[:, 2].min()),
        "takeover": bool(rec.get("producer_switches")),
        "ticks": int(len(mode)),
        "goal_steps_over": int((goal_dt > STEP + TOL).any(axis=1).sum()),
        "has_cmd": "cmd_target" in files,
    }
    return v, m


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    verify = "--verify" in sys.argv
    camp = Path(args[0]) if args else ROOT / "results" / "fault_campaign"
    recs = [json.loads(l) for l in (camp / "episodes.jsonl").read_text().splitlines() if l.strip()]
    per = defaultdict(lambda: defaultdict(int))
    rows, bad = [], []
    for r in recs:
        if not r.get("log") or not find_log(r, camp).exists():
            bad.append((r["i"], "no log"))
            continue
        v, m = check(r, camp)
        rows.append({"i": r["i"], "fault": r["fault"], "seed": r["seed"], "fault_tick": r.get("fault_tick_qnx"),
                     "violations": v, **m})
        p = per[r["fault"]]
        p["n"] += 1
        p["success"] += m["success"]
        p["held"] += m["held"]
        p["takeover"] += m["takeover"]
        for k, x in v.items():
            p["viol_" + k] += x > 0
            if x:
                bad.append((r["i"], k))
    inv = ["speed", "frozen", "caught", "operator", "cube", "restarted"]
    total = {k: sum(per[f]["viol_" + k] for f in per) for k in inv}
    n = sum(per[f]["n"] for f in per)
    ticks = sum(x["ticks"] for x in rows)
    print(f"{n} episodes, {ticks} control ticks checked")
    print(f"{'fault':12s} {'n':>4s} {'success':>8s} {'held':>6s} {'takeover':>8s}  violations")
    for f, p in per.items():
        print(f"{f:12s} {p['n']:4d} {p['success']:4d}/{p['n']:<3d} {p['held']:6d} {p['takeover']:8d}  "
              + " ".join(f"{k}={p['viol_' + k]}" for k in inv))
    print("episodes with a violation:", sum(total.values()), total)
    worst = max((x["max_step_ratio"] for x in rows), default=0)
    gs = sum(x["goal_steps_over"] for x in rows)
    print(f"servo goal registers stepped more than their limit on {gs} of {ticks} ticks (lost bus packets; measured)")
    print(f"largest joint step / its servo limit: {worst:.3f}; lowest cube z: "
          f"{min((x['min_cube_z'] for x in rows), default=0):.3f} m")
    summary = {"episodes": n, "ticks": ticks, "invariants": inv, "violations": total, "bad": bad,
               "per_fault": {f: dict(p) for f, p in per.items()}, "largest_step_ratio": worst, "rows": rows}
    failed = any(total.values()) or any(b[1] == "no log" for b in bad)
    if verify:
        old = json.loads((camp / "summary.json").read_text())
        new = json.loads(json.dumps(summary))
        diff = [k for k in new if not same(new[k], old.get(k))]
        print("verify: recomputed from the per-tick logs,", "DIFFERS from summary.json in " + ", ".join(diff) if diff
              else "identical to the committed summary.json")
        failed = failed or bool(diff)
    else:
        (camp / "summary.json").write_bytes(json.dumps(summary, indent=1).encode())  # LF, on Windows too
    sys.exit(1 if failed else 0)


def same(a, b):
    """Equal, with floats compared to 1e-6 (numpy versions differ in the last digits)."""
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-6 * max(1.0, abs(a))
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


if __name__ == "__main__":
    main()
