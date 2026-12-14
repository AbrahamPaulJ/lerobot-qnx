#!/bin/bash
# Rogue-policy test, one arm: bring the system up with tests/test_rogue.c in the second policy slot, run N episodes,
# write results/rogue/<arm>.json. The VM of the arm's image must be running (one VM at a time).
#   scripts/rogue-arms.sh secure|secure_nolock|secure_hostile|plain|plain_nolock [episodes]
# plain_nolock is the control arm: no security policy and no self-lock, so the attacks get through and the count
# shows what the test can detect.
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
arm=${1:?arm}; N=${2:-10}
case $arm in
  secure)         export QNXVM=~/qnxvm-sec ROGUE_ARGS="" ;;
  secure_nolock)  export QNXVM=~/qnxvm-sec ROGUE_ARGS="-n" ;;
  secure_hostile) export QNXVM=~/qnxvm-sec ROGUE_ARGS="-H" ;;
  plain)          export QNXVM=~/qnxvm ROGUE_ARGS="" ;;
  plain_nolock)   export QNXVM=~/qnxvm ROGUE_ARGS="-n" ;;
  plain_hostile)  export QNXVM=~/qnxvm ROGUE_ARGS="-H" ;;
  *) echo "unknown arm $arm"; exit 2 ;;
esac
export ROGUE=1
ALOHA_TASK=gym_aloha/AlohaTransferCube-v0 bash $Q/scripts/robot-restart.sh | tail -1
bash $Q/scripts/up-slm.sh | tail -4
cd $Q/sim && ~/lerobot-env/bin/python rogue_run.py --arm $arm --episodes $N --seed0 ${SEED0:-1000} --out ../results/rogue/$arm.json
