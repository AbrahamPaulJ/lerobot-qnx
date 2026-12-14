#!/bin/bash
# Build and run the on-target tests on the QNX VM: armd behaviour against a fake robot, policyd's containment
# (abilities locked, MsgSend timeouts), the Dynamixel protocol code, and ONNX Runtime golden parity.
set -e
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
source ~/qnx800/qnxsdp-env.sh >/dev/null
OUT=~/lerobot-qnx/bin
qcc -Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter -I$Q/src $Q/tests/test_armd.c -o $OUT/test_armd -lsocket -lm
qcc -Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter -I$Q/src $Q/src/armd.c $Q/src/dxl.c -o $OUT/armd -lsocket -lm
qcc -Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -Wextra -I$Q/src $Q/tests/test_dxl.c $Q/src/dxl.c -o $OUT/test_dxl -lsocket
qcc -Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -Wextra -I$Q/src $Q/tests/test_secure.c -o $OUT/test_secure -lsocket -lsecpol
$VM ssh 'mkdir -p /data/lerobot/tests'
$VM put $OUT/test_armd /data/lerobot/tests/
$VM put $OUT/armd /data/lerobot/tests/armd
$VM put $OUT/test_dxl /data/lerobot/tests/
$VM put $OUT/test_secure /data/lerobot/tests/
$VM ssh 'cd /data/lerobot/tests
  echo "== armd behaviour (fake robot on localhost)"
  ./armd -n /dev/robot/test0 -s 127.0.0.1 -p 7100 > /tmp/armd-test.log 2>&1 &
  tp=$!   # only the test instance: the live armd keeps running
  sleep 1; ./test_armd /dev/robot/test0 7100; rc=$?
  echo "== policyd containment (lq_secure.h: abilities locked, MsgSend timeouts)"
  cap=$(sed -n "s/.*procnto.* -P \([0-9]*\).*/\1/p" /proc/boot/.script 2>/dev/null | head -1)
  [ -n "$cap" ] || cap=$(pidin -p 1 arg 2>/dev/null | sed -n "s/.* -P \([0-9]*\).*/\1/p" | head -1)
  echo "   image: procnto -P ${cap:-default}"
  ./test_secure /dev/robot/test0 $cap || rc=1
  kill $tp
  echo "== Dynamixel Protocol 2.0 (src/dxl.c)"
  ./test_dxl | tail -1; [ $? = 0 ] && ./test_dxl >/dev/null || rc=1
  echo "== ONNX Runtime on QNX vs PyTorch (golden)"
  cd /data/lerobot && LD_LIBRARY_PATH=/data/lerobot/lib ./ort_golden act.onnx golden 2>/dev/null
  exit $rc'
