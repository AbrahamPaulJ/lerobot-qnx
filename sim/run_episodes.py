"""Run TransferCube episodes on the QNX pipeline: reset through /dev/robot/arm0, watch the status page until the task
succeeds or the episode's 400 ticks (8 s) are used, and record armd's own counters for each episode. The status page
is polled over ssh, so it stops a little after tick 400; the final score (strict_success) is computed from the robot
simulator's per-tick logs by tools/rescore_strict.py: reward 4 before tick 400.

usage: python run_episodes.py --episodes 50 --seed0 1000 --out ../results/qnx_run.json [--note "..."]
Needs: robot_server.py running on this host; armd + policyd running on the QNX VM (scripts/up.sh).
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

VM = str(Path(__file__).resolve().parent.parent / "scripts" / "vm.sh")
MAX_TICKS = 400
# Between episodes the operator stops the arm, waits for the inference that is still running on the old episode to
# finish, then resets. A reset in the middle of an inference made the new episode's first chunk share the CPUs with
# that stale inference: it arrived at tick ~70 instead of ~30, and the arm then held for 10 to 20 ticks around
# tick 100 (seen in the per-tick logs on Dec 14).
RESET = "echo stop > /dev/robot/arm0; sleep 0.8; echo reset {seed} > /dev/robot/arm0"


def ssh(cmd):
    return subprocess.run(["bash", VM, "ssh", cmd], capture_output=True, text=True, timeout=30).stdout


def status():
    s = ssh("cat /dev/robot/arm0")
    num = lambda pat: int(re.search(pat, s).group(1)) if re.search(pat, s) else None  # noqa: E731
    return {
        "episode": num(r"episode (\d+)"), "tick": num(r"tick (\d+)"),
        "mode": (re.search(r"mode (\w+)", s) or [None, None])[1],
        "chunks": num(r"chunks accepted (\d+)"), "refused": num(r"refused (\d+)"),
        "latency_avg": float(re.search(r"avg ([\d.]+)", s).group(1)) if "avg" in s else None,
        "held": num(r"held (\d+)"), "clamped": num(r"rate-clamped (\d+)"),
        "link_timeouts": num(r"link timeouts (\d+)"), "overruns": num(r"overruns (\d+)"),
        "best_reward": num(r"best (-?\d+)"), "success": "SUCCESS" in s,
        "producer": num(r"producer pid (\d+)"), "producer_switches": num(r"switches (\d+)"), "raw": s,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=10)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--out", default="")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    runs, faults = [], []
    for i in range(a.episodes):
        seed = a.seed0 + i
        st0 = status()
        before = st0["episode"] or 0
        if st0["mode"] == "FAULT":  # a latched fault would void every later episode: do the operator's part, and say so
            m = re.search(r"fault  : (.*)", st0["raw"])
            faults.append({"before_seed": seed, "fault": m.group(1) if m else "?"})
            print(f"armd was in FAULT ({faults[-1]['fault']}): operator run", flush=True)
            ssh("echo run > /dev/robot/arm0")
            time.sleep(1)
        ssh(RESET.format(seed=seed))
        t0 = time.time()
        while True:
            time.sleep(0.5)
            st = status()
            if st["episode"] == before:
                if time.time() - t0 > 10:
                    raise SystemExit("armd did not reset (robot link down?)")
                continue
            if st["success"] or (st["tick"] or 0) >= MAX_TICKS:
                break
        st.pop("raw")
        st["seed"] = seed
        runs.append(st)
        print(f"seed {seed}: {'SUCCESS' if st['success'] else 'fail'} at tick {st['tick']} | chunks {st['chunks']} "
              f"latency {st['latency_avg']} held {st['held']} clamped {st['clamped']} "
              f"link-timeouts {st['link_timeouts']} overruns {st['overruns']}", flush=True)
    ok = sum(r["success"] for r in runs)
    print(f"QNX pipeline, as polled: success {ok}/{len(runs)} = {ok / len(runs):.0%}")
    ssh("echo reset 0 > /dev/robot/arm0")  # the robot writes an episode's per-tick log at the next reset
    time.sleep(4)
    ssh("echo stop > /dev/robot/arm0")
    if a.out:
        Path(a.out).write_text(json.dumps({"note": a.note, "success": ok, "episodes": len(runs), "faults_cleared": faults,
                                          "runs": runs},
                                          indent=1))
        # the polled status stops ~10-140 ticks after tick 400: score from the per-tick logs, as the host does
        subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent / "tools" / "rescore_strict.py"),
                        a.out, "--write"])


if __name__ == "__main__":
    main()
