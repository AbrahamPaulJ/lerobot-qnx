"""Terminal captures for the video, taken on the final (secure) image during the Dec 14 measurement block. Each one
is a real session on the QNX target during a real episode (video/term_capture.py records command, exact output and
when it ran); the episode's per-tick log is kept next to it for the replay.

  status, failover   the two existing sessions, as video/capture_all.sh takes them
  killloop           /data/lerobot/bin/kill-loop during one episode, then the status page and SLM's log
  rogue              the rogue's own count lines for one episode on the secure image, then the status page
  rogue_control      the same on the image without a policy and without the self-lock (run from the plain step)

usage: python3 scripts/night-captures.py [session ...]     (default: status failover killloop rogue)
Writes video/captures/<name>.json and <name>.episode, copies the replay log to results/episodes/selected/, and
records every take (kept or not) in results/night/captures.json. A take is kept if the task was done in the
episode (reward 4); at most 3 takes per session, the last one is kept whatever happened, and the record says so.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

Q = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Q / "video"))
import term_capture as tc  # noqa: E402

CAP = Q / "video" / "captures"
SEL = Q / "results" / "episodes" / "selected"
NIGHT = Q / "results" / "night"


def pick_seed(path, good, default):
    try:
        return good(path)
    except Exception as e:  # the result it would choose from is missing: say so and use the default
        print(f"seed choice from {path} failed ({e}): using {default}")
        return default


def killloop_seed(p):
    recs = [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    ok = [r for r in recs if r.get("success_polled") and (r.get("final_tick") or 999) <= 420 and r["n_kills"] >= 1]
    return max(ok, key=lambda r: r["n_kills"])["seed"]


def rogue_seed(p):
    runs = json.loads(Path(p).read_text())["runs"]
    return next(r["seed"] for r in runs if r.get("strict"))


def sessions():
    ks = pick_seed(Q / "results" / "kill_loop" / "episodes.jsonl", killloop_seed, 1005)
    rs = pick_seed(Q / "results" / "rogue" / "secure.json", rogue_seed, 1004)
    rc = pick_seed(Q / "results" / "rogue" / "plain_nolock.json", rogue_seed, 1004)
    rogue = lambda seed: [("episode", seed), ("wait", 440),  # noqa: E731
                          ("show", 'grep "^rogue:" /tmp/rogue.log | tail -14'),
                          ("show", "cat /dev/robot/arm0 | head -4")]
    return {
        "status": tc.SESSIONS["status"], "failover": tc.SESSIONS["failover"],
        "killloop": [("episode", ks), ("wait", 5),
                     ("show", "/data/lerobot/bin/kill-loop 400 50"),
                     ("show", "cat /dev/robot/arm0 | head -4"),
                     ("show", "tail -3 /tmp/slm.log")],
        "rogue": rogue(rs), "rogue_control": rogue(rc),
    }


def take(name, steps):
    events, t0 = [], None
    for kind, arg in steps:
        if kind == "episode":
            tc.ssh("echo stop > /dev/robot/arm0")
            time.sleep(0.8)
            tc.new_episode(arg)
        elif kind == "wait":
            tc.wait_tick(arg)
        elif kind == "pause":
            time.sleep(arg)
        else:
            t = time.time()
            t0 = t0 or t
            text = tc.ssh(arg)
            events.append({"t": round(t - t0, 3), "done": round(time.time() - t0, 3), "cmd": arg,
                           "out": text.rstrip("\n")})
            print(f"# {arg}\n{text}", flush=True)
    time.sleep(8)  # let the episode run on (the replay continues past the terminal)
    tc.ssh("echo reset 0 > /dev/robot/arm0")  # closes the episode so the robot writes its log
    time.sleep(3)
    log = max((Q / "results" / "episodes").glob("*.npz"), key=os.path.getmtime)
    d = np.load(log, allow_pickle=True)
    hit = np.nonzero(d["reward"] >= 4)[0]
    done_tick = int(d["tick"][hit[0]]) if len(hit) else None
    return {"session": name, "captured": time.strftime("%Y-%m-%d %H:%M:%S"), "events": events}, log, done_tick


def stack(rogue):
    env = dict(os.environ, ROGUE="1" if rogue else "0", ROGUE_ARGS=os.environ.get("ROGUE_ARGS", ""))
    subprocess.run("ALOHA_TASK=gym_aloha/AlohaTransferCube-v0 bash scripts/robot-restart.sh | tail -1; "
                   "bash scripts/up-slm.sh | tail -2; sleep 3", shell=True, cwd=Q, env=env)


def main():
    names = sys.argv[1:] or ["status", "failover", "killloop", "rogue"]
    S = sessions()
    CAP.mkdir(parents=True, exist_ok=True)
    SEL.mkdir(parents=True, exist_ok=True)
    NIGHT.mkdir(parents=True, exist_ok=True)
    rec_path = NIGHT / "captures.json"
    record = json.loads(rec_path.read_text()) if rec_path.exists() else {}
    up = None
    for name in names:
        want_rogue = name.startswith("rogue")
        if name != "rogue_control" and up != want_rogue:  # rogue_control: the plain step has the stack up already
            stack(want_rogue)
            up = want_rogue
        takes = []
        for n in range(1, 4):
            cap, log, done_tick = take(name, S[name])
            takes.append({"take": n, "episode_log": log.name, "task_done_tick": done_tick})
            print(f"{name} take {n}: task done at tick {done_tick} ({log.name})", flush=True)
            if done_tick is not None:
                break
        (CAP / f"{name}.json").write_text(json.dumps(cap, indent=1), newline="\n")
        (CAP / f"{name}.episode").write_text(str(log) + "\n", newline="\n")
        shutil.copy2(log, SEL / f"{name}_{log.name}")
        if name == "killloop":
            import re
            kills = [{"tick": int(t), "pid": int(p)} for e in cap["events"]
                     for t, p in re.findall(r"tick (\d+): kill -9 (\d+)", e["out"])]
            (CAP / "killloop.kills.json").write_text(json.dumps(kills), newline="\n")
            takes[-1]["kills"] = kills
        record[name] = {"seed": S[name][0][1], "takes": takes, "kept_take": takes[-1]["take"],
                        "kept_take_task_done": takes[-1]["task_done_tick"] is not None,
                        "replay_log": f"results/episodes/selected/{name}_{log.name}"}
        rec_path.write_text(json.dumps(record, indent=1), newline="\n")
    tc.ssh("echo stop > /dev/robot/arm0")


if __name__ == "__main__":
    main()
