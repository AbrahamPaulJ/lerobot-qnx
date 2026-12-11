#!/bin/bash
# Rerun every armd-dependent QNX result with the new armd (servo speed limits + 25-tick takeover ramp).
# Same configurations as the published runs; only armd changed (and the VM has 2 GB). Each step is skipped if its
# output already exists, so a rerun after a stop continues where it left off. ~2 h on an idle PC.
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
S=$R/scripts
PY=~/lerobot-env/bin/python
VM="bash $R/scripts/vm.sh"
cd $R && sed -i 's/\r$//' scripts/*.sh site/record_runs.sh
bash scripts/vm.sh ssh true 2>/dev/null || bash $S/vm-start-2g.sh || exit 1
$VM ssh 'test -f /data/lerobot/insertion.onnx' || $VM put ~/lerobot-qnx/insertion/act.onnx /data/lerobot/insertion.onnx
log() { echo "[$(date +%H:%M:%S)] $*"; }
stack() {  # stack TASK MODEL BUS STANDBY
  ALOHA_TASK=$1 bash scripts/robot-restart.sh | tail -1
  MODEL=$2 BUS=$3 STANDBY=$4 bash scripts/up-slm.sh 2>&1 | grep -E "serving|loaded|bus " | head -5
  $VM ssh 'grep serving /tmp/armd.log | tail -1'
  sleep 3
}
episodes() {  # episodes N OUT NOTE
  (cd sim && $PY run_episodes.py --episodes $1 --seed0 1000 --out $2 --note "$3" 2>&1 | grep -E "^results|strict|Error|Traceback")
}
NOTE="new armd (servo speed limits 0.063/0.096 rad/tick + 25-tick takeover ramp), VM 2 GB"
CUBE=gym_aloha/AlohaTransferCube-v0

O=results/qnx_ensemble_servo_50.json
[ -f $O ] || { log "1/6 UDP 50"; stack $CUBE act.onnx 0 1; episodes 50 $R/$O "UDP link, SLM, hot standby; $NOTE"; }
D=results/fault_servo
[ -f $D/seed1019.json ] || { log "2/6 hot standby kill batch (UDP)"; stack $CUBE act.onnx 0 1; OUTDIR=fault_servo bash scripts/fault-batch.sh | tail -1; }
D=results/fault-restart-only_servo
[ -f $D/seed1019.json ] || { log "3/6 restart-only kill batch (UDP, one policyd)"; stack $CUBE act.onnx 0 0; OUTDIR=fault-restart-only_servo bash scripts/fault-batch.sh | tail -1; }
O=results/qnx_bus_servo_50.json
[ -f $O ] || { log "4/6 servo buses 50"; stack $CUBE act.onnx 1 1; episodes 50 $R/$O "armd -B servo buses, SLM, hot standby; $NOTE"; }
O=results/qnx_insertion_servo_20.json
[ -f $O ] || { log "5/6 insertion 20"; stack gym_aloha/AlohaInsertion-v0 insertion.onnx 1 1; episodes 20 $R/$O "AlohaInsertion, lerobot/act_aloha_sim_insertion_human, armd -B servo buses, SLM, hot standby; $NOTE"
  ls -t results/episodes/2026*.npz | head -21 > results/insertion_servo_logs.txt; }
O=results/host_L25_ensemble_outage_servo.json
[ -f $O ] || { log "6/6 host outage control (CPU)"; $VM stop >/dev/null 2>&1; pkill -f "[r]obot_server.py"; sleep 2
  (cd sim && $PY eval_host.py --model ~/lerobot-qnx/act.onnx --episodes 20 --latency 25 --mode ensemble --max-step servo --ramp 25 --outage 100:290 --max-steps 900 --out $R/$O 2>&1 | grep -E "^latency|Error"); }
log "ALL DONE"
