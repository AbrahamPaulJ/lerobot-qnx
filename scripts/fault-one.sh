#!/bin/bash
# One fault trial (kill the producing policyd at tick KILL_AT) plus the policyd role changes it caused.
cd "$(dirname "${BASH_SOURCE[0]}")/../sim"
python3 fault_demo.py --seed ${SEED:-1002} --kill-at ${KILL_AT:-100} ${EXTRA:-} --out ../results/${OUT:-standby_seed1002}.json 2>&1 | tail -${LINES_:-14}
bash ../scripts/vm.sh ssh 'grep -h -E "ACTIVE|standby" /tmp/policyd-a.log /tmp/policyd-b.log | tail -6'
