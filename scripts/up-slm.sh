#!/bin/bash
# Start armd, camd and policyd under QNX's System Launch and Monitor (slm), which restarts each one if it dies.
# Works on both images: the plain one (~/qnxvm) and the one with the security policy (QNXVM=~/qnxvm-sec), where
# slm runs with the type lerobot_slm_t and gives each component its own type (SLM:type in the config).
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
pgrep -f "[r]obot_server.py" >/dev/null || bash $Q/scripts/robot-restart.sh
$VM ssh 'mkdir -p /data/lerobot/config'
T=/tmp/lerobot.slm.run.xml
cp $Q/config/lerobot.slm.xml $T
# BUS=0: armd drives the joints over the plain UDP link instead of the two emulated Dynamixel servo buses
[ "${BUS:-1}" = 0 ] && sed -i 's| -B [^<]*||' $T
# STANDBY=0: one policyd only (no hot standby; SLM restart is the only recovery), as in results/fault-restart-only*
[ "${STANDBY:-1}" = 0 ] && sed -i '/<SLM:component name="policyd-b">/,/<\/SLM:component>/d' $T
# ENSEMBLE=0: armd -E, newest chunk only (no temporal ensembling): the "without the design" baseline on QNX
[ "${ENSEMBLE:-1}" = 0 ] && sed -i 's|<SLM:args>-P 50|<SLM:args>-P 50 -E|' $T
# ROGUE=1: the second policy slot runs tests/test_rogue.c instead of policyd: same command line, user, type,
# environment and directory, so it starts exactly as policyd does (ROGUE_ARGS adds its own options)
if [ "${ROGUE:-0}" = 1 ]; then
  sed -i '/<SLM:component name="policyd-b">/,/<\/SLM:component>/{s|bin/policyd<|bin/rogue<|;s|-t 4 -P 10<|-t 4 -P 10 '"${ROGUE_ARGS:-}"'<|;s|policyd-b.log|rogue.log|}' $T
fi
# MODEL=insertion.onnx: another exported ACT policy in /data/lerobot (start the robot with the matching ALOHA_TASK)
MODEL=${MODEL:-act.onnx}
sed -i "s|/data/lerobot/act.onnx|/data/lerobot/$MODEL|g" $T
# an image without a security policy has no types to give
$VM ssh 'test -x /proc/boot/secpolpush' || sed -i '/<SLM:type>/d' $T
$VM put $T /data/lerobot/config/lerobot.slm.xml
$VM ssh "cd /data/lerobot; M=$MODEL; "'export LD_LIBRARY_PATH=/data/lerobot/lib
  slay -f slm armd camd policyd rogue 2>/dev/null; sleep 1
  for l in policyd-a policyd-b rogue camd; do : > /tmp/$l.log; chmod 666 /tmp/$l.log; done  # they do not run as root
  pidin -p slogger2 | grep -q slogger2 || slogger2
  [ -f $M.opt ] || bin/policyd -m $M -t 4 -O 2>&1 | grep -v "Schema error"
  chmod 644 $M.opt; chmod -R a+rX /data/lerobot
  ON=""; [ -x /proc/boot/secpolpush ] && ON="on -T lerobot_slm_t"
  $ON /data/lerobot/bin/slm -V -R 30/min /data/lerobot/config/lerobot.slm.xml > /tmp/slm.log 2>&1 &
  sleep ${UP_WAIT:-14}; pidin -F "%a %b %N %p %U" | grep -E "slm|armd|camd|policyd|rogue"
  tail -3 /tmp/policyd-a.log /tmp/policyd-b.log /tmp/camd.log 2>/dev/null | grep -v Schema; grep "bus " /tmp/armd.log | tail -2'
