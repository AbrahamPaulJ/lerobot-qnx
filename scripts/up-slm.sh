#!/bin/bash
# Start armd + policyd under QNX's System Launch and Monitor (slm), which restarts policyd if it dies.
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
pgrep -f "[r]obot_server.py" >/dev/null || bash $Q/scripts/robot-restart.sh
$VM ssh 'mkdir -p /data/lerobot/config'
# BUS=0: armd drives the joints over the plain UDP link instead of the two emulated Dynamixel servo buses
CFG=$Q/config/lerobot.slm.xml
if [ "${BUS:-1}" = 0 ]; then sed 's| -B [^<]*||' $CFG > /tmp/lerobot.slm.xml; CFG=/tmp/lerobot.slm.xml; fi
# STANDBY=0: one policyd only (no hot standby; SLM restart is the only recovery), as in results/fault-restart-only*
if [ "${STANDBY:-1}" = 0 ]; then
  sed '/<SLM:component name="policyd-b">/,/<\/SLM:component>/d' $CFG > /tmp/lerobot.slm.one.xml; CFG=/tmp/lerobot.slm.one.xml
fi
# ENSEMBLE=0: armd -E, newest chunk only (no temporal ensembling): the "without the design" baseline on QNX
if [ "${ENSEMBLE:-1}" = 0 ]; then sed 's|<SLM:args>-P 50|<SLM:args>-P 50 -E|' $CFG > /tmp/lerobot.slm.e.xml; CFG=/tmp/lerobot.slm.e.xml; fi
# MODEL=insertion.onnx: another exported ACT policy in /data/lerobot (start the robot with the matching ALOHA_TASK)
MODEL=${MODEL:-act.onnx}
sed "s|/data/lerobot/act.onnx|/data/lerobot/$MODEL|g" $CFG > /tmp/lerobot.slm.run.xml
$VM put /tmp/lerobot.slm.run.xml /data/lerobot/config/lerobot.slm.xml
$VM ssh "cd /data/lerobot; M=$MODEL; "'export LD_LIBRARY_PATH=/data/lerobot/lib
  slay -f slm armd policyd 2>/dev/null; sleep 1
  for l in a b; do : > /tmp/policyd-$l.log; chmod 666 /tmp/policyd-$l.log; done  # policyd runs as qnxuser
  pidin -p slogger2 | grep -q slogger2 || slogger2
  [ -f $M.opt ] || bin/policyd -m $M -t 4 -O 2>&1 | grep -v "Schema error"
  chmod 644 $M.opt; chmod -R a+rX /data/lerobot
  id qnxuser
  /data/lerobot/bin/slm -V -R 30/min /data/lerobot/config/lerobot.slm.xml > /tmp/slm.log 2>&1 &
  sleep 12; pidin -F "%a %b %N %p %U" | grep -E "slm|armd|policyd"; tail -2 /tmp/policyd-a.log /tmp/policyd-b.log | grep -v Schema; grep "bus " /tmp/armd.log | tail -2'
