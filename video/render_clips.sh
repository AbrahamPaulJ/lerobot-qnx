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
$PY render_episode.py "$(cat $V/captures/status.episode)" $V/work/clips/run.mp4 --until 200
$PY render_episode.py "$(cat $V/captures/failover.episode)" $V/work/clips/failover.mp4 --until 200 --fault $V/work/failover_fault.json
$PY $V/term_render.py $V/captures/status.json $V/work/clips/term_status.mp4
$PY $V/term_render.py $V/captures/failover.json $V/work/clips/term_failover.mp4
# scenes of the Dec 14 block, rendered when their captures exist (scripts/night-captures.py)
if [ -f $V/captures/killloop.json ]; then
  $PY render_episode.py "$(cat $V/captures/killloop.episode)" $V/work/clips/killloop.mp4 --until 420 --kills $V/captures/killloop.kills.json
  $PY $V/term_render.py $V/captures/killloop.json $V/work/clips/term_killloop.mp4
fi
for s in rogue rogue_control; do
  [ -f $V/captures/$s.json ] && $PY $V/term_render.py $V/captures/$s.json $V/work/clips/term_$s.mp4
done
[ -f $V/captures/rogue.json ] && $PY render_episode.py "$(cat $V/captures/rogue.episode)" $V/work/clips/rogue.mp4 --until 200
ls -la $V/work/clips
