#!/bin/bash
# Host sweep: success rate vs inference latency, aligned vs naive chunk execution (50 episodes each, same seeds).
source ~/lerobot-env/bin/activate
cd "$(dirname "${BASH_SOURCE[0]}")/../sim"
R=../results
N=${N:-50}
python eval_host.py --model ~/lerobot-qnx/act.onnx --episodes $N --latency 0 --out $R/host_sync.json 2>&1 | tail -1
for L in 25 50 75; do
  for M in aligned naive; do
    python eval_host.py --model ~/lerobot-qnx/act.onnx --episodes $N --latency $L --mode $M --out $R/host_L${L}_${M}.json 2>&1 | tail -1
  done
done
