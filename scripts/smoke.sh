#!/bin/bash
# Quick end-to-end check: restart the robot sim, make sure the QNX side is up under SLM, run 3 episodes.
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash $D/robot-restart.sh
pidin_ok=$(bash $D/vm.sh ssh 'pidin -p armd' | grep -c armd)
[ "$pidin_ok" -gt 0 ] || bash $D/up-slm.sh > /dev/null 2>&1
cd $D/../sim && python3 run_episodes.py --episodes ${N:-3} --seed0 ${SEED0:-1002} | tail -$(( ${N:-3} + 1 ))
