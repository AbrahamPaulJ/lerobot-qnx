#!/bin/bash
# Render every filmed scene into work/clips/: replays of the captured QNX runs + the captured terminal sessions.
set -e
V="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=~/lerobot-env/bin/python
mkdir -p $V/work/clips
# caption data for the failover replay, taken from the captured terminal session (kill tick, killed pid, new producer)
$PY - "$V/captures/failover.json" "$V/work/failover_fault.json" <<'PY'
import json, re, sys
cap = json.load(open(sys.argv[1]))
kill = next(e for e in cap["events"] if "kill-active-at" in e["cmd"])
m = re.search(r"tick (\d+): kill -9 (\d+)", kill["out"])
timeline = []
for e in cap["events"]:
    t, p = re.search(r" tick (\d+) ", e["out"]), re.search(r"producer pid (\d+)", e["out"])
    if t and p: timeline.append({"tick": int(t.group(1)), "producer": int(p.group(1))})
json.dump({"kill_at": int(m.group(1)), "killed_pid": m.group(2), "timeline": timeline}, open(sys.argv[2], "w"))
print("kill at tick", m.group(1), "pid", m.group(2), "timeline", timeline)
PY
cd $V/../sim
# the replay log of each captured session is named in results/night/captures.json (kept takes of the Dec 14 block)
log() { $PY -c "import json,sys;print('$V/../'+json.load(open('$V/../results/night/captures.json'))[sys.argv[1]]['replay_log'])" $1; }
# the kill-loop replay is the 20-episode run's seed 1004 (two kills before the task is done), not the captured take
KL=20261214-183311_seed1004
$PY render_episode.py "$(log status)" $V/work/clips/run.mp4 --until 200
$PY render_episode.py $V/../results/kill_loop/episodes/$KL.npz $V/work/clips/killloop.mp4 --until 60 --kills $V/../results/kill_loop/kills/$KL.json
$PY $V/term_render.py $V/captures/failover.json $V/work/clips/term_failover.mp4
$PY $V/term_render.py $V/captures/rogue.json $V/work/clips/term_rogue.mp4
ls -la $V/work/clips
