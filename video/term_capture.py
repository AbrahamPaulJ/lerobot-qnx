"""Capture a real QNX terminal session for the video: each step runs on the QNX VM over ssh; we record the command,
its exact output and the wall time it ran at. Steps marked hidden run off camera (set-up). Nothing is typed or edited
afterwards: term_render.py draws exactly this record.

usage: python3 video/term_capture.py <session> <out.json>      sessions: status, failover
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

VM = str(Path(__file__).resolve().parent.parent / "scripts" / "vm.sh")


def ssh(cmd):
    return subprocess.run(["bash", VM, "ssh", cmd], capture_output=True, text=True, timeout=60).stdout


def tick():
    m = re.search(r" tick (\d+) ", ssh("cat /dev/robot/arm0"))
    return int(m.group(1)) if m else 0


def wait_tick(n):
    while tick() < n:
        time.sleep(0.5)  # each poll is an ssh session on the target: keep it light (it competes with the policy)


def new_episode(seed):
    # right after "reset" the status page still shows the previous episode's tick: wait for the new one to start
    ssh(f"echo reset {seed} > /dev/robot/arm0")
    while tick() >= 50:
        time.sleep(0.5)


def producer():
    m = re.search(r"producer pid (\d+)", ssh("cat /dev/robot/arm0"))
    return m.group(1) if m else "0"


SESSIONS = {
    "status": [
        ("episode", 1045), ("wait", 60),
        ("show", 'pidin -f anpU | grep -E "slm|armd|policyd" | sort -u'),
        ("show", "cat /dev/robot/arm0"),
        ("pause", 1.5),
        ("show", "cat /dev/robot/arm0"),
    ],
    "failover": [
        ("episode", 1004), ("wait", 5),
        ("show", "cat /dev/robot/arm0 | head -2"),
        ("show", "/data/lerobot/bin/kill-active-at 150"),   # waits on QNX for tick 150, then kills the producer
        ("pause", 0.5), ("show", "cat /dev/robot/arm0 | head -3"),
        ("pause", 0.8), ("show", "cat /dev/robot/arm0 | head -3"),
        ("pause", 1.0), ("show", 'pidin -f anpU | grep -E "policyd" | sort -u'),
        ("show", "tail -1 /tmp/slm.log"),
        ("pause", 2.0), ("show", "cat /dev/robot/arm0 | head -4"),
    ],
}


def main():
    name, out = sys.argv[1], Path(sys.argv[2])
    events, t0 = [], None
    for kind, arg in SESSIONS[name]:
        if kind == "hidden":
            ssh(arg)
        elif kind == "episode":
            new_episode(arg)
        elif kind == "wait":
            wait_tick(arg)
        elif kind == "pause":
            time.sleep(arg)
        else:
            cmd = arg
            t = time.time()
            t0 = t0 or t
            text = ssh(cmd)
            events.append({"t": round(t - t0, 3), "done": round(time.time() - t0, 3), "cmd": cmd,
                           "out": text.rstrip("\n")})
            print(f"[{t - t0:6.2f}] # {cmd}\n{text}", flush=True)
    out.write_text(json.dumps({"session": name, "captured": time.strftime("%Y-%m-%d %H:%M:%S"), "events": events},
                              indent=1))


if __name__ == "__main__":
    main()
