"""Fault injection on the QNX pipeline: start an episode, kill -9 the policy process that is currently producing chunks,
and record what armd does (status page every 0.5 s) while the hot standby takes over and SLM restarts the dead one.

The kill runs on QNX itself (a shell loop watching /dev/robot/arm0), so it lands on the exact tick, and it targets the
producer pid that armd reports, not every policyd.

usage: python fault_demo.py --seed 1002 --kill-at 100 [--max-ticks 900] [--kill-all] [--out ../results/x.json]
"""
import argparse
import json
import re
import threading
import time
from pathlib import Path

from run_episodes import ssh, status


def policyd_pids():
    out = ssh("pidin -p policyd -f a")
    return sorted(int(x) for x in re.findall(r"^\s*(\d+)\s*$", out, flags=re.M))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1002)
    ap.add_argument("--kill-at", type=int, default=100, help="tick at which the producing policyd gets kill -9")
    ap.add_argument("--kill-all", action="store_true", help="kill every policyd (no standby left: armd must hold)")
    ap.add_argument("--max-ticks", type=int, default=900)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    pids_before = policyd_pids()
    before = status()["episode"] or 0
    victim = "slay -s KILL policyd" if a.kill_all else \
        r"p=$(sed -n 's/.*producer pid \([0-9]*\).*/\1/p' /dev/robot/arm0); kill -s KILL $p"
    trigger = (f"echo reset {a.seed} > /dev/robot/arm0; sleep 1; "
               r"while :; do t=$(sed -n 's/.* tick \([0-9]*\) .*/\1/p' /dev/robot/arm0); "
               f"[ \"${{t:-0}}\" -ge {a.kill_at} ] && break; sleep 0.05; done; "
               f"{victim}; echo killed pid ${{p:-all}} at tick $t")
    kill_out = {}
    th = threading.Thread(target=lambda: kill_out.update(out=ssh(trigger)), daemon=True)
    th.start()
    timeline, killed_at, killed_pid = [], None, None
    while True:
        time.sleep(0.5)
        st = status()
        if st["episode"] == before:
            continue
        st.pop("raw")
        st["wall"] = time.time()
        timeline.append(st)
        print(f"tick {st['tick']:5d} mode {st['mode']:5s} held {st['held']:4d} chunks {st['chunks']:3d} "
              f"producer {st['producer']} reward {st['best_reward']}{'  SUCCESS' if st['success'] else ''}",
              flush=True)
        if killed_at is None and not th.is_alive():
            m = re.search(r"killed pid (\S+) at tick (\d+)", kill_out.get("out", ""))
            killed_pid, killed_at = (m.group(1), int(m.group(2))) if m else ("?", -1)
            print(f"--- kill -9 policyd pid {killed_pid} at tick {killed_at} (on QNX)", flush=True)
        if st["success"] or st["tick"] >= a.max_ticks:
            break
    time.sleep(2)
    pids_after = policyd_pids()
    last = timeline[-1]
    res = {"seed": a.seed, "kill_all": a.kill_all, "kill_at": killed_at, "killed_pid": killed_pid,
           "pids_before": pids_before, "pids_after": pids_after,
           "standby_took_over": bool(last["producer_switches"]), "success": last["success"],
           "final_tick": last["tick"], "held_ticks": last["held"], "timeline": timeline}
    print(f"result: {'SUCCESS' if res['success'] else 'fail'} at tick {res['final_tick']}, held {res['held_ticks']} "
          f"ticks, producer switches {last['producer_switches']}, policyd {pids_before} -> {pids_after}")
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
