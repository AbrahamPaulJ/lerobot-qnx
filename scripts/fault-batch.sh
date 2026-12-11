#!/bin/bash
# 20 fault trials: kill -9 the producing policyd at tick 100 of each episode (seeds 1000-1019, 900 ticks allowed).
# OUTDIR=fault (hot standby running) or fault-restart-only (single policyd: SLM restart only).
cd "$(dirname "${BASH_SOURCE[0]}")/../sim"
D=../results/${OUTDIR:-fault}
mkdir -p $D
for s in $(seq 1000 1019); do
  python3 fault_demo.py --seed $s --kill-at 100 --max-ticks 900 --out $D/seed$s.json 2>&1 | tail -1
done
python3 - "$D" <<'PY'
import json, glob, sys
r = [json.load(open(f)) for f in sorted(glob.glob(sys.argv[1] + "/seed*.json"))]
ok = sum(x["success"] for x in r)
print(f"{sys.argv[1]}: {ok}/{len(r)} succeeded after kill -9 at tick 100; "
      f"standby took over {sum(1 for x in r if x.get('standby_took_over'))}/{len(r)}; "
      f"mean held {sum(x['held_ticks'] for x in r)/len(r):.0f} ticks")
PY
