"""Fault campaign: many episodes on the live QNX system (scripts/up-slm.sh, servo buses, hot standby), each with one
fault at a random tick, so the safety claims rest on counts, not on a few filmed runs. Checkpointed: one JSON line
per episode in <out>/episodes.jsonl; a rerun skips the episodes already done. tools/check_invariants.py then checks
every per-tick log.

Faults (cycled, so each gets a quarter of the episodes):
  kill_one     kill -9 of the policyd producing the current chunk (on QNX, at the exact tick); the standby takes over
  kill_all     kill -9 of every policyd; armd holds while SLM restarts them
  overload     a servo raises an overload error on its bus (torque off); armd must FAULT and hold until the operator
               writes "run" (sent 1.5 s later), then reboot the servo
  bus_silence  one arm's bus stops answering for 0.5 s; armd must FAULT and hold until "run"

usage: python3 fault_campaign.py [--n 200] [--out ../results/fault_campaign] [--max-ticks 700] [--seed 20261210]
"""
import argparse
import json
import random
import re
import socket
import threading
import time
from pathlib import Path

from run_episodes import ssh, status

HERE = Path(__file__).resolve().parent
EPISODES = HERE.parent / "results" / "episodes"
FAULTS = ["kill_one", "kill_all", "overload", "bus_silence"]
MASTER_IDS = [1, 2, 4, 6, 7, 8, 9]


def policyd_pids():
    out = ssh("pidin -p policyd -f a")
    return sorted(int(x) for x in re.findall(r"^\s*(\d+)\s*$", out, flags=re.M))


def inject(msg):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(2)
    s.sendto(msg.encode(), ("127.0.0.1", 7002))
    return s.recv(64).decode().strip()


def wait_policies(n=2, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        p = policyd_pids()
        if len(p) >= n:
            return p
        time.sleep(1)
    return policyd_pids()


def run_one(i, a, rng):
    seed = 1000 + i % 50
    fault = FAULTS[i % len(FAULTS)]
    at = rng.randint(60, 350)
    pids_before = wait_policies()
    ssh("echo run > /dev/robot/arm0")  # clear any STOP or FAULT left over (a fault ends with the operator's run)
    before = status()["episode"] or 0
    wait_loop = (f"echo reset {seed} > /dev/robot/arm0; sleep 1; "
                 r"while :; do t=$(sed -n 's/.* tick \([0-9]*\) .*/\1/p' /dev/robot/arm0); "
                 f"[ \"${{t:-0}}\" -ge {at} ] && break; sleep 0.05; done; ")
    rec = {"i": i, "seed": seed, "fault": fault, "at_planned": at, "pids_before": pids_before}
    out = {}
    if fault == "kill_one":
        cmd = wait_loop + (r"p=$(sed -n 's/.*producer pid \([0-9]*\).*/\1/p' /dev/robot/arm0); kill -s KILL $p; "
                           r"echo fault at tick $t pid $p")
    elif fault == "kill_all":
        cmd = wait_loop + "slay -s KILL policyd; echo fault at tick $t pid all"
    else:
        cmd = wait_loop + "echo fault at tick $t"
    th = threading.Thread(target=lambda: out.update(o=ssh(cmd)), daemon=True)
    th.start()
    th.join(60)
    m = re.search(r"fault at tick (\d+)", out.get("o", ""))
    rec["fault_tick_qnx"] = int(m.group(1)) if m else None
    if fault == "overload":
        arm, sid = rng.choice(["left", "right"]), rng.choice(MASTER_IDS)
        rec["inject"] = [f"{arm} overload {sid}", inject(f"{arm} overload {sid}")]
        time.sleep(1.5)
        ssh("echo run > /dev/robot/arm0")
        rec["operator_run_wall"] = time.time()
    elif fault == "bus_silence":
        arm = rng.choice(["left", "right"])
        rec["inject"] = [f"{arm} drop 1.0", inject(f"{arm} drop 1.0")]
        time.sleep(0.5)
        inject(f"{arm} clear")
        time.sleep(1.0)
        ssh("echo run > /dev/robot/arm0")
        rec["operator_run_wall"] = time.time()
    last = None
    t0 = time.time()
    while time.time() - t0 < 120:
        st = status()
        if st["episode"] != before:
            last = st
            if st["success"] or (st["tick"] or 0) >= a.max_ticks:
                break
        time.sleep(0.5)
    ssh("echo reset 0 > /dev/robot/arm0")  # closes the episode: the robot writes its per-tick log
    time.sleep(3)
    logs = sorted(EPISODES.glob(f"2026*_seed{seed}.npz"), key=lambda p: p.stat().st_mtime)
    rec["log"] = str(logs[-1].relative_to(HERE.parent)).replace("\\", "/") if logs else None
    rec["pids_after"] = wait_policies()
    if last:
        last.pop("raw", None)
        rec.update({"success_polled": last["success"], "final_tick": last["tick"], "held": last["held"],
                    "producer_switches": last["producer_switches"], "mode_end": last["mode"]})
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--out", default=str(HERE.parent / "results" / "fault_campaign"))
    ap.add_argument("--max-ticks", type=int, default=700)
    ap.add_argument("--seed", type=int, default=20261210)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jl = out / "episodes.jsonl"
    done = {json.loads(l)["i"] for l in jl.read_text().splitlines() if l.strip()} if jl.exists() else set()
    for i in range(a.n):
        if i in done:
            continue
        rng = random.Random(a.seed * 1000 + i)
        t = time.time()
        rec = run_one(i, a, rng)
        rec["wall_s"] = round(time.time() - t, 1)
        with jl.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"[{time.strftime('%H:%M:%S')}] {i + 1}/{a.n} {rec['fault']:11s} seed {rec['seed']} tick "
              f"{rec.get('fault_tick_qnx')} -> {'SUCCESS' if rec.get('success_polled') else 'fail'} "
              f"(held {rec.get('held')}, policyd {len(rec['pids_after'])}) {rec['wall_s']} s", flush=True)
    print("CAMPAIGN DONE")


if __name__ == "__main__":
    main()
