"""Kill loop: episodes on the live QNX system (scripts/up-slm.sh, servo buses, hot standby under SLM) during which
scripts/target/kill-loop kills whichever policy process is active, again and again. Reported as counts: kills,
takeovers, task done, held ticks. Checkpointed like the fault campaign (one JSON line per episode), in the same
layout, so tools/check_invariants.py checks every per-tick log:
    python3 tools/check_invariants.py results/kill_loop

usage: python3 kill_loop.py [--n 20] [--seed0 1000] [--out ../results/kill_loop] [--max-ticks 700] [--dwell 50]
Each episode also gets <out>/kills/<log name>.json, a list of {"tick": N, "pid": P} for sim/render_episode.py --kills.
"""
import argparse
import json
import re
import threading
import time
from pathlib import Path

from fault_campaign import EPISODES, wait_policies
from run_episodes import RESET, ssh, status

HERE = Path(__file__).resolve().parent


def run_one(i, a):
    seed = a.seed0 + i
    pids_before = wait_policies()
    ssh("echo run > /dev/robot/arm0")
    before = status()["episode"] or 0
    out = {}
    cmd = RESET.format(seed=seed) + f"; sleep 1; /data/lerobot/bin/kill-loop {a.max_ticks} {a.dwell}"
    th = threading.Thread(target=lambda: out.update(o=ssh(cmd)), daemon=True)
    th.start()
    last, t0 = None, time.time()
    while time.time() - t0 < 120:
        st = status()
        if st["episode"] != before:
            last = st
            if st["success"] or (st["tick"] or 0) >= a.max_ticks:
                break
        time.sleep(0.5)
    th.join(20)
    slm = ssh("grep -c -i 'restart' /tmp/slm.log").strip()
    ssh("echo reset 0 > /dev/robot/arm0")  # closes the episode: the robot writes its per-tick log
    time.sleep(3)
    kills = [{"tick": int(t), "pid": int(p)} for t, p in re.findall(r"tick (\d+): kill -9 (\d+)", out.get("o", ""))]
    logs = sorted(EPISODES.glob(f"2026*_seed{seed}.npz"), key=lambda p: p.stat().st_mtime)
    rec = {"i": i, "seed": seed, "fault": "kill_loop", "dwell_ticks": a.dwell, "kills": kills, "n_kills": len(kills),
           "fault_tick_qnx": kills[0]["tick"] if kills else None, "pids_before": pids_before,
           "log": str(logs[-1].relative_to(HERE.parent)).replace("\\", "/") if logs else None,
           "target_output": [ln for ln in out.get("o", "").splitlines() if ln.strip()],
           "slm_restart_lines_so_far": int(slm) if slm.isdigit() else None}
    rec["pids_after"] = wait_policies()
    if last:
        last.pop("raw", None)
        rec.update({"success_polled": last["success"], "final_tick": last["tick"], "held": last["held"],
                    "producer_switches": last["producer_switches"], "mode_end": last["mode"]})
    if logs:
        kd = Path(a.out) / "kills"
        kd.mkdir(parents=True, exist_ok=True)
        (kd / (logs[-1].stem + ".json")).write_text(json.dumps(kills), newline="\n")
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--out", default=str(HERE.parent / "results" / "kill_loop"))
    ap.add_argument("--max-ticks", type=int, default=700)
    ap.add_argument("--dwell", type=int, default=50)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jl = out / "episodes.jsonl"
    done = {json.loads(l)["i"] for l in jl.read_text().splitlines() if l.strip()} if jl.exists() else set()
    for i in range(a.n):
        if i in done:
            continue
        rec = run_one(i, a)
        with jl.open("a", newline="\n") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"[{time.strftime('%H:%M:%S')}] {i + 1}/{a.n} seed {rec['seed']}: {rec['n_kills']} kills at ticks "
              f"{[k['tick'] for k in rec['kills']]}, takeovers {rec.get('producer_switches')}, "
              f"{'TASK DONE' if rec.get('success_polled') else 'not done'} (held {rec.get('held')}, "
              f"policyd back: {len(rec['pids_after'])})", flush=True)
    recs = [json.loads(l) for l in jl.read_text().splitlines() if l.strip()]
    print(f"KILL LOOP DONE: {sum(r['n_kills'] for r in recs)} kills in {len(recs)} episodes, task done in "
          f"{sum(bool(r.get('success_polled')) for r in recs)}")


if __name__ == "__main__":
    main()
