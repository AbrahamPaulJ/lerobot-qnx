#!/bin/bash
# Record the runs shown on the replay site, with the live system (scripts/up-slm.sh) running. Each run's per-tick
# log is copied to results/episodes/selected/ (committed) and its fault record to site/records/.
# usage: bash site/record_runs.sh [normal standby killall overload]
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
SEL=$Q/results/episodes/selected
mkdir -p $SEL $Q/site/records
inject() { python3 -c "import socket,sys;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.settimeout(2);s.sendto(sys.argv[1].encode(),('127.0.0.1',7002));s.recv(64)" "$1"; }
tick() { $VM ssh 'cat /dev/robot/arm0' | sed -n 's/.* tick \([0-9]*\) .*/\1/p'; }
wait_tick() { while [ "$(tick)" -lt "$1" ] 2>/dev/null; do sleep 0.3; done; }
# right after "reset" the status still shows the previous episode's tick: wait for the new episode to start first
new_episode() { $VM ssh "echo reset $1 > /dev/robot/arm0"; while [ "$(tick)" -ge 50 ] 2>/dev/null; do sleep 0.2; done; }
keep() {  # close the episode so the robot writes its log, then keep the newest log under a stable name
  $VM ssh 'echo reset 0 > /dev/robot/arm0'; sleep 3
  f=$(ls -t $Q/results/episodes/2026*.npz | head -1); cp "$f" "$SEL/$1.npz"; echo "$1 <- $(basename $f)"
}
ARGS="${*:-normal standby killall overload}"
want() { [[ " $ARGS " == *" $1 "* ]]; }

if want normal; then
  new_episode 1045; wait_tick 650; keep normal_1045
fi
if want standby; then
  (cd $Q/sim && python3 fault_demo.py --seed 1004 --kill-at 120 --max-ticks 700 --out $Q/site/records/standby_1004.json | tail -2)
  keep standby_1004
fi
if want killall; then
  (cd $Q/sim && python3 fault_demo.py --seed 1004 --kill-at 120 --kill-all --max-ticks 900 --out $Q/site/records/killall_1004.json | tail -2)
  keep killall_1004
fi
if want overload; then
  new_episode 1045; $VM put $Q/scripts/wait_tick.sh /data/lerobot/wait_tick.sh >/dev/null
  t=$($VM ssh 'sh /data/lerobot/wait_tick.sh 150')
  inject "left overload 6"; echo "injected left overload 6 (wait ended at tick $t)"
  sleep 1.5; $VM ssh 'echo run > /dev/robot/arm0'; echo "run at tick $(tick)"
  wait_tick 800; keep overload_1045
fi
