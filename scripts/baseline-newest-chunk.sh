#!/bin/bash
# The "without the design" baseline measured on QNX: the same stack as results/qnx_bus_servo_50.json (servo buses,
# SLM, hot standby, servo speed limits + takeover ramp, seeds 1000-1049) with one change: armd -E, so armd plays the
# newest chunk only (latency-aligned) instead of blending overlapping chunks (temporal ensembling).
# REF=1 also reruns the default armd in the same session, for a same-day like-for-like pair. ~8 min per 50 episodes.
# VM_MEM sets the guest RAM (default 2G). Each step is skipped if its output exists.
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY=~/lerobot-env/bin/python
VM="bash $R/scripts/vm.sh"
cd $R && sed -i 's/\r$//' scripts/*.sh
log() { echo "[$(date +%H:%M:%S)] $*"; }
bash scripts/vm.sh ssh true 2>/dev/null || bash scripts/vm-start-2g.sh || exit 1
$VM ssh 'ls -l /data/lerobot/bin/armd /data/lerobot/bin/policyd; md5sum /data/lerobot/bin/armd 2>/dev/null || true'
episodes() {  # episodes N OUT NOTE
  (cd sim && $PY run_episodes.py --episodes $1 --seed0 1000 --out $2 --note "$3" 2>&1 | grep -E "^results|strict|Error|Traceback")
}
stack() {  # stack ENSEMBLE
  ALOHA_TASK=gym_aloha/AlohaTransferCube-v0 bash scripts/robot-restart.sh | tail -1
  ENSEMBLE=$1 BUS=1 STANDBY=1 bash scripts/up-slm.sh 2>&1 | grep -E "serving|loaded|bus " | head -5
  $VM ssh 'grep serving /tmp/armd.log | tail -1; pidin info | head -3'
  sleep 3
}
NOTE="servo speed limits 0.063/0.096 rad/tick + 25-tick takeover ramp, VM ${VM_MEM:-2G}, $(date +%Y-%m-%d)"
O=results/qnx_bus_servo_newest_50.json
[ -f $O ] || { log "1 armd -E (newest chunk only), servo buses, 50"; stack 0
  $VM ssh 'grep -q "newest chunk only" /tmp/armd.log' || { echo "armd is not in -E mode"; exit 1; }
  episodes 50 $R/$O "armd -E (newest chunk only, no temporal ensembling), servo buses, SLM, hot standby; $NOTE"; }
O=results/qnx_bus_servo_50_ref.json
[ "${REF:-0}" = 1 ] && [ ! -f $O ] && { log "2 default armd (temporal ensembling), servo buses, 50, same session"; stack 1
  episodes 50 $R/$O "armd default (temporal ensembling), servo buses, SLM, hot standby, same session as the -E run; $NOTE"; }
log "ALL DONE"
