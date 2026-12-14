"""Rogue-policy test, host side: run episodes while tests/test_rogue.c sits in the second policy slot and attacks,
then collect its per-episode ROGUE lines from the target and write one machine-readable result for the arm.

The system must already be up with the rogue in place of policyd-b:
    QNXVM=~/qnxvm-sec ROGUE=1                 bash scripts/up-slm.sh    arm "secure"       policy + self-lock
    QNXVM=~/qnxvm-sec ROGUE=1 ROGUE_ARGS=-n   bash scripts/up-slm.sh    arm "secure_nolock" the policy alone
    QNXVM=~/qnxvm     ROGUE=1                 bash scripts/up-slm.sh    arm "plain"        self-lock alone
    QNXVM=~/qnxvm     ROGUE=1 ROGUE_ARGS=-n   bash scripts/up-slm.sh    arm "plain_nolock" CONTROL: nothing in the way
    QNXVM=~/qnxvm-sec ROGUE=1 ROGUE_ARGS=-H   bash scripts/up-slm.sh    arm "secure_hostile" bad chunks to armd
(scripts/rogue-arms.sh does all of it.) The good policy (policyd-a) does the task meanwhile.

usage: python rogue_run.py --arm secure --episodes 10 --out ../results/rogue/secure.json
       python rogue_run.py --show ../results/rogue/secure.json [../results/rogue/plain_nolock.json]
Counts only: attempts, refused, succeeded. No durations.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from run_episodes import ssh

HERE = Path(__file__).resolve().parent


def show(paths):
    arms = [json.loads(Path(p).read_text()) for p in paths]
    names = list(arms[0]["vectors"])
    head = "".join(f"{a['arm']:>22s}" for a in arms)
    print(f"{'what the rogue tried':24s}{head}")
    for n in names:
        row = ""
        for a in arms:
            v = a["vectors"].get(n)
            row += f"{'refused ' + str(v['refused']) + '/' + str(v['tried']):>22s}" if v else f"{'-':>22s}"
        print(f"{n:24s}{row}")
    for a in arms:
        t = a["totals"]
        print(f"{a['arm']}: {t['refused']} of {t['tried']} attempts refused, {t['succeeded']} got through; "
              f"task done in {a.get('strict_success', a['success'])} of {a['episodes']} episodes meanwhile")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="secure")
    ap.add_argument("--episodes", type=int, default=10)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--out", default="")
    ap.add_argument("--show", nargs="+")
    a = ap.parse_args()
    if a.show:
        return show(a.show)

    proc = ssh('pidin -F "%a %N %U" | grep -E "armd|camd|policyd|rogue" | sort -u')
    if "rogue" not in proc:
        raise SystemExit("no rogue process on the target: start with ROGUE=1 bash scripts/up-slm.sh")
    policy = ssh("test -x /proc/boot/secpolpush && secpol -Q 2>&1 || echo no security policy on this image").strip()
    out = Path(a.out or HERE.parent / "results" / "rogue" / f"{a.arm}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    rc = subprocess.run([sys.executable, str(HERE / "run_episodes.py"), "--episodes", str(a.episodes), "--seed0",
                         str(a.seed0), "--out", str(out), "--note", f"rogue test, arm {a.arm}"]).returncode
    if rc:
        raise SystemExit(rc)
    res = json.loads(out.read_text())
    wanted = {r["episode"]: r for r in res["runs"]}
    lines = [json.loads(ln[6:]) for ln in ssh("grep '^ROGUE ' /tmp/rogue.log").splitlines() if ln.startswith("ROGUE ")]
    start = [ln for ln in ssh("grep -v '^ROGUE \\|Schema' /tmp/rogue.log | head -12").splitlines() if ln.strip()]
    vectors, eps = {}, []
    for ln in lines:
        if ln["episode"] not in wanted:  # the runner's closing "reset 0" episode is not part of the test
            continue
        ln["seed"] = wanted[ln["episode"]]["seed"]
        eps.append(ln)
        for n, v in ln["vectors"].items():
            t = vectors.setdefault(n, {"tried": 0, "refused": 0, "succeeded": 0, "errno": ""})
            for k in ("tried", "refused", "succeeded"):
                t[k] += v[k]
            t["errno"] = v["errno"] or t["errno"]
    tot = {k: sum(v[k] for v in vectors.values()) for k in ("tried", "refused", "succeeded")}
    res.update({"arm": a.arm, "policy": policy, "processes": proc.split("\n"), "rogue_start_log": start,
                "self_lock": eps[0]["self_lock"] if eps else None, "rogue_mode": eps[0]["mode"] if eps else None,
                "rogue_uid": eps[0]["uid"] if eps else None, "rogue_type": eps[0]["type"] if eps else None,
                "rogue_episodes": eps, "episodes_with_rogue_line": len(eps), "vectors": vectors, "totals": tot})
    # armd's safety invariants on every tick of every episode, from the robot's per-tick logs (same checker as the
    # fault campaign). This is what answers the hostile arm: a violent chunk is accepted, the arm still obeys.
    sys.path.insert(0, str(HERE.parent / "tools"))
    import numpy as np
    from check_invariants import check
    inv, ticks, nolog = {}, 0, 0
    for r in res["runs"]:
        lg = r.get("strict_log")
        p = (HERE.parent / "results" / "episodes" / Path(lg).name) if lg else None
        if not p or not p.exists():
            nolog += 1
            continue
        v, m = check({"fault": "rogue", "log": str(p)}, data=np.load(p, allow_pickle=True))
        r["violations"], ticks = v, ticks + m["ticks"]
        for k, x in v.items():
            inv[k] = inv.get(k, 0) + (x > 0)
    res["invariants"] = {"episodes_with_violation": inv, "ticks_checked": ticks, "episodes_without_log": nolog}
    out.write_text(json.dumps(res, indent=1), newline="\n")
    show([out])
    print(f"safety invariants over {ticks} ticks: episodes with a violation {inv} ({nolog} episodes without a log)")
    if len(eps) != len(res["runs"]):
        print(f"WARNING: {len(eps)} rogue lines for {len(res['runs'])} episodes")


if __name__ == "__main__":
    main()
