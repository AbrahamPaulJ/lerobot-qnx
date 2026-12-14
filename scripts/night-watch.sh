#!/bin/bash
# Watcher for scripts/night-block.sh: a deadline, not a mirror. Reads results/night/current (step, start, expected
# minutes) and the artefacts the steps write, prints one line every 5 minutes, and EXITS with a message when
#   a step has run for twice its expected time (OVERRUN), the block stopped (STOPPED), finished (DONE),
#   or nothing at all is running (the runner died: no current step, no DONE).
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
N=$Q/results/night
sleep 20
while :; do
  [ -f $N/DONE ] && { echo "DONE: $(cat $N/DONE); steps: $(tr '\n' ' ' < $N/state)"; exit 0; }
  [ -f $N/STOPPED ] && { echo "STOPPED: $(cat $N/STOPPED)"; tail -5 $N/night.log; exit 3; }
  if [ ! -f $N/current ]; then
    sleep 15
    [ -f $N/current ] || [ -f $N/DONE ] || [ -f $N/STOPPED ] || { echo "RUNNER GONE: no step running, not done"; tail -5 $N/night.log; exit 4; }
    continue
  fi
  read name start exp < $N/current
  el=$(( ($(date +%s) - start) / 60 ))
  camp=$(wc -l < $Q/results/fault_campaign_prereg/episodes.jsonl 2>/dev/null || echo 0)
  kl=$(wc -l < $Q/results/kill_loop/episodes.jsonl 2>/dev/null || echo 0)
  newest=$(ls -t $Q/results/episodes/*.npz 2>/dev/null | head -1)
  age=$(( ($(date +%s) - $(stat -c %Y "$newest" 2>/dev/null || echo 0)) / 60 ))
  echo "[$(date +%H:%M)] step $name: ${el} of ~${exp} min; campaign $camp/200, kill loop $kl/20, newest per-tick log ${age} min old"
  [ "$el" -ge $((exp * 2)) ] && { echo "OVERRUN $name: ${el} min, expected ${exp}"; tail -8 $N/night.log; exit 2; }
  sleep 300
done
