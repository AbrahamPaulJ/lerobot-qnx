#!/bin/sh
# Runs on QNX: return once armd's tick reaches $1. record_runs.sh uses it so a fault lands on the intended tick
# (polling from the host costs a few hundred ms per ssh call, about 20 ticks).
while :; do
  t=$(sed -n 's/.* tick \([0-9]*\) .*/\1/p' /dev/robot/arm0)
  [ "${t:-0}" -ge "$1" ] && break
  sleep 0.05 2>/dev/null || sleep 1
done
echo "$t"
