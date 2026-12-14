#!/bin/bash
# Recording run for the security policy. On the develop image (scripts/sec-image.sh develop, booted, staged),
# secpolgenerate watches every process type and writes down what it uses. This script makes the system do
# everything it legitimately does, once: start under SLM, run episodes, lose and regain each process, servo-bus
# faults and the operator's recovery, the on-target tests. Then it saves secpolgenerate's draft policy to
# config/secpol/generated.secpol. config/secpol/lerobot.secpol is that draft with our four types written by hand
# (the draft records what happened, and policyd_t must get less than that: see the comments there).
# The rogue test is NOT part of the recording: nothing it tries may end up allowed.
export QNXVM=${QNXVM:-~/qnxvm-sec}
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
PY=~/lerobot-env/bin/python
cd $Q
log() { echo "[$(date +%H:%M:%S)] $*"; }
$VM ssh 'test -e /dev/secpolgenerate/policy' || { echo "not a develop image (no /dev/secpolgenerate)"; exit 1; }
episodes() { (cd sim && $PY run_episodes.py --episodes $1 --seed0 ${2:-1000} --out /tmp/sec_record_$3.json 2>&1 | tail -2); }

log "1 servo buses, hot standby"
ALOHA_TASK=gym_aloha/AlohaTransferCube-v0 bash scripts/robot-restart.sh | tail -1
bash scripts/up-slm.sh > /tmp/sec-record-up.log 2>&1; tail -4 /tmp/sec-record-up.log
episodes 2 1002 bus
log "2 kill the active policy, kill both, kill camd, kill armd (SLM restarts each)"
$VM ssh 'echo reset 1004 > /dev/robot/arm0; sleep 3; /data/lerobot/bin/kill-active-at 100; sleep 6
  slay -s KILL policyd; sleep 12; slay -s KILL camd; sleep 5; slay -s KILL armd; sleep 8
  echo stop > /dev/robot/arm0; echo run > /dev/robot/arm0; cat /dev/robot/arm0 | head -2; cat /dev/robot/cam0
  pidin -F "%a %N %U" | grep -E "armd|camd|policyd" | sort -u; tail -3 /tmp/slm.log'
log "3 servo-bus faults and the operator's run"
bash scripts/robot-restart.sh | tail -1; bash scripts/up-slm.sh > /tmp/sec-record-up.log 2>&1
bash tests/bus-faults.sh 2>&1 | grep -E "PASS|FAIL|failed"
log "4 one policy only (restart-only configuration), UDP link"
STANDBY=0 BUS=0 bash scripts/up-slm.sh > /tmp/sec-record-up.log 2>&1
episodes 2 1002 udp1
$VM ssh 'grep chunk /tmp/policyd-a.log | tail -3'
log "5 on-target tests"
bash tests/run-on-target.sh 2>&1 | grep -v "Schema error" | tail -12
log "6 back to the full stack, then save the draft policy"
bash scripts/up-slm.sh > /tmp/sec-record-up.log 2>&1
episodes 1 1002 final
mkdir -p config/secpol
$VM ssh 'cat /dev/secpolgenerate/policy' > config/secpol/generated.secpol
$VM ssh 'cat /dev/secpolgenerate/errors' > /tmp/secpol-errors.txt
wc -l config/secpol/generated.secpol /tmp/secpol-errors.txt
log "DONE"
