#!/bin/bash
# The measurement block of Dec 14: everything measured on the final system, in one go, resumable.
#   bash scripts/night-block.sh            run (or continue) the block
# State: results/night/state (one finished step per line); log: results/night/night.log; the step now running:
# results/night/current ("name start_epoch expected_minutes"), which scripts/night-watch.sh reads.
# The caller holds the heavy lock for the whole block. The secure VM (~/qnxvm-sec) must be running at the start.
#
# Validity rule of the 50-seed reference, written before the run: the block continues only if the strict success
# count is 32 to 44 of 50 (38 of 50 on Dec 10, give or take two standard deviations of a 50-episode count).
# Outside that, the block stops and says so (results/night/STOPPED).
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd $Q
N=$Q/results/night; mkdir -p $N
PY=~/lerobot-env/bin/python
CUBE=gym_aloha/AlohaTransferCube-v0
REF_LO=32; REF_HI=44
exec >> $N/night.log 2>&1
log() { echo "[$(date +%H:%M:%S)] $*"; }
ram_wait() {  # pause while Windows has under 2 GB free (up to 30 min), as the brief asks
  for i in $(seq 60); do
    kb=$(powershell.exe -NoProfile -Command "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory" 2>/dev/null | tr -d '\r')
    [ -z "$kb" ] && return 0
    [ "$kb" -ge 2000000 ] && return 0
    log "free RAM $((kb / 1024)) MB < 2 GB: waiting"; sleep 30
  done
}
step() {  # step NAME EXPECTED_MIN FUNCTION
  grep -qx "$1" $N/state 2>/dev/null && { log "skip $1 (done)"; return 0; }
  ram_wait
  echo "$1 $(date +%s) $2" > $N/current
  log "START $1 (expected ${2} min)"
  if $3; then echo "$1" >> $N/state; log "DONE $1"; else log "FAILED $1"; echo "$1 failed" > $N/STOPPED; rm -f $N/current; exit 1; fi
}
stack() {  # normal system: servo buses, both policies under SLM
  ALOHA_TASK=$CUBE bash scripts/robot-restart.sh | tail -1
  bash scripts/up-slm.sh 2>&1 | tail -8
  sleep 3
}
keep_logs() {  # keep_logs DIR: copy the per-tick logs a campaign-style run names into DIR/episodes/
  mkdir -p $1/episodes
  $PY - "$1" <<'EOF'
import json, shutil, sys
from pathlib import Path
camp = Path(sys.argv[1]); root = Path.cwd(); n = 0
for l in (camp / "episodes.jsonl").read_text().splitlines():
    r = json.loads(l)
    if r.get("log") and (root / r["log"]).exists():
        shutil.copy2(root / r["log"], camp / "episodes" / Path(r["log"]).name); n += 1
print(f"kept {n} per-tick logs in {camp / 'episodes'}")
EOF
}

s_build_tests() {
  export QNXVM=~/qnxvm-sec
  sed -i 's/\r$//' scripts/*.sh scripts/target/* tests/*.sh
  DEPLOY=1 bash scripts/build-qnx.sh 2>&1 | grep -E "error|deployed" ; bash scripts/vm.sh ssh 'ls /data/lerobot/bin/rogue /data/lerobot/bin/kill-loop' || return 1
  bash scripts/vm.sh ssh 'secpol -Q; pidin -p 1 arg | tail -1' > $N/image-secure.txt
  bash tests/run-on-target.sh > $N/on-target-secure.txt 2>&1; rc=$?
  grep -E "passed|PASS|FAIL" $N/on-target-secure.txt
  return $rc
}
s_reference() {
  export QNXVM=~/qnxvm-sec
  stack
  O=$Q/results/qnx_bus_secure_50.json
  (cd sim && $PY run_episodes.py --episodes 50 --seed0 1000 --out $O --note "secure image (security policy enforced, procnto -P 40), armd -B servo buses, camd, SLM, hot standby, VM 2 GB; Dec 14 night block") || return 1
  ok=$($PY -c "import json;print(json.load(open('$O'))['strict_success'])")
  log "reference: strict $ok/50 (valid band $REF_LO to $REF_HI)"
  echo "$ok" > $N/reference-strict.txt
  if [ "$ok" -lt $REF_LO ] || [ "$ok" -gt $REF_HI ]; then
    echo "reference $ok/50 outside $REF_LO..$REF_HI: block stopped before the campaign" > $N/STOPPED
    log "REFERENCE INVALID: stopping"; rm -f $N/current; exit 3
  fi
}
s_campaign() {
  export QNXVM=~/qnxvm-sec
  stack
  (cd sim && $PY fault_campaign.py --plan ../faults/plan.json --out ../results/fault_campaign_prereg) || return 1
  [ "$(wc -l < results/fault_campaign_prereg/episodes.jsonl)" = 200 ] || return 1
  keep_logs results/fault_campaign_prereg
  $PY tools/check_invariants.py results/fault_campaign_prereg > $N/campaign-check.txt 2>&1; echo "checker exit $?" >> $N/campaign-check.txt
  cat $N/campaign-check.txt
}
s_killloop() {
  export QNXVM=~/qnxvm-sec
  stack
  (cd sim && $PY kill_loop.py --n 20 --seed0 1000 --out ../results/kill_loop) || return 1
  keep_logs results/kill_loop
  $PY tools/check_invariants.py results/kill_loop > $N/killloop-check.txt 2>&1; echo "checker exit $?" >> $N/killloop-check.txt
  cat $N/killloop-check.txt
}
s_rogue_secure() {
  for arm in secure secure_nolock secure_hostile; do
    bash scripts/rogue-arms.sh $arm 10 2>&1 | tail -22 || return 1
    [ -f results/rogue/$arm.json ] || return 1
  done
}
s_captures() {
  export QNXVM=~/qnxvm-sec
  $PY scripts/night-captures.py 2>&1 | tail -40
}
s_plain() {
  # the image without a security policy: the control arms of the rogue test, and the on-target tests there
  QNXVM=~/qnxvm-sec; [ -f $QNXVM/output/qemu.pid ] && kill "$(cat $QNXVM/output/qemu.pid)" 2>/dev/null; rm -f $QNXVM/output/qemu.pid
  pkill -f "[r]obot_server.py"; sleep 5; rm -f /tmp/qnxssh-*
  export QNXVM=~/qnxvm
  VM_MEM=2G bash scripts/vm-start-2g.sh || return 1
  DEPLOY=1 bash scripts/build-qnx.sh 2>&1 | grep -E "error|deployed"
  bash scripts/vm.sh ssh 'ls /proc/boot/secpolpush 2>&1 | tail -1; pidin -p 1 arg | tail -1' > $N/image-plain.txt
  bash tests/run-on-target.sh > $N/on-target-plain.txt 2>&1
  grep -E "passed|PASS|FAIL" $N/on-target-plain.txt
  for arm in plain plain_hostile plain_nolock; do
    bash scripts/rogue-arms.sh $arm 10 2>&1 | tail -22 || return 1
    [ -f results/rogue/$arm.json ] || return 1
  done
  ROGUE_ARGS=-n $PY scripts/night-captures.py rogue_control 2>&1 | tail -24   # the stack is still plain_nolock's (the last arm)
  [ -f $QNXVM/output/qemu.pid ] && kill "$(cat $QNXVM/output/qemu.pid)" 2>/dev/null; rm -f $QNXVM/output/qemu.pid
  pkill -f "[r]obot_server.py"; true
}

rm -f $N/STOPPED
log "=== night block (re)started, HEAD $(git rev-parse --short HEAD) ==="
step build_tests 5 s_build_tests
step reference 14 s_reference
step campaign 80 s_campaign
step killloop 10 s_killloop
step rogue_secure 14 s_rogue_secure
step captures 12 s_captures
step plain 25 s_plain
rm -f $N/current
echo "all done $(date +%H:%M:%S)" > $N/DONE
log "=== NIGHT BLOCK DONE ==="
