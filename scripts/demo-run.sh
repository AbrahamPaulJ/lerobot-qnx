#!/bin/bash
# Record a demo episode: kill -9 the producing policyd at tick KILL_AT, then render the logged run as video.
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd $D/../sim
SEED=${SEED:-1004}; KILL_AT=${KILL_AT:-120}
python3 fault_demo.py --seed $SEED --kill-at $KILL_AT --out ../results/demo_seed$SEED.json | tail -3
bash $D/vm.sh ssh "echo reset 0 > /dev/robot/arm0"   # closes the episode so the robot writes its log
sleep 3
EP=$(ls -t ../results/episodes/*_seed$SEED.npz | head -1)
echo "episode log: $EP"
mkdir -p ../media
~/lerobot-env/bin/python render_episode.py "$EP" ../media/demo_seed$SEED.mp4 --camera ${CAMERA:-angle}
