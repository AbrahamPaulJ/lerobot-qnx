#!/bin/bash
# Re-record the replay site's live runs with the current armd (servo buses, SLM, hot standby), as on Dec 10.
# The fail and insertion replays are taken from the rerun logs instead (see site/runs.json).
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $R/scripts/vm.sh"
cd $R && sed -i 's/\r$//' scripts/*.sh site/record_runs.sh
bash scripts/vm.sh ssh true 2>/dev/null || bash scripts/vm-start-2g.sh || exit 1
ALOHA_TASK=gym_aloha/AlohaTransferCube-v0 bash scripts/robot-restart.sh | tail -1
MODEL=act.onnx BUS=1 STANDBY=1 bash scripts/up-slm.sh 2>&1 | grep -E "serving|loaded|bus " | head -5
$VM ssh 'grep serving /tmp/armd.log | tail -1'
sleep 3
bash site/record_runs.sh "$@"
echo "RECORD DONE"
