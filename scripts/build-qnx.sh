#!/bin/bash
# Cross-compile armd, camd, policyd and the rogue-policy test for QNX 8 x86_64 and (with DEPLOY=1) copy them to the VM's /data/lerobot/bin.
set -e
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source ~/qnx800/qnxsdp-env.sh >/dev/null
S=~/qnx-sysroot/usr
OUT=~/lerobot-qnx/bin
mkdir -p $OUT
CF="-Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter -I$Q/src"
qcc $CF $Q/src/armd.c $Q/src/dxl.c -o $OUT/armd -lsocket -lm
qcc $CF $Q/src/camd.c -o $OUT/camd -lsocket
qcc $CF -I$S/include/onnxruntime $Q/src/policyd.c $S/lib/libonnxruntime.so -lsecpol -lm \
    -Wl,--allow-shlib-undefined -o $OUT/policyd
qcc $CF -I$S/include/onnxruntime $Q/tests/test_rogue.c $S/lib/libonnxruntime.so -lsecpol -lsocket -lm \
    -Wl,--allow-shlib-undefined -o $OUT/rogue
ls -la $OUT
if [ "${DEPLOY:-0}" = 1 ]; then
  bash $Q/scripts/vm.sh ssh 'slay -f slm armd camd policyd rogue 2>/dev/null; sleep 1; mkdir -p /data/lerobot/bin'
  bash $Q/scripts/vm.sh put $OUT/armd /data/lerobot/bin/
  bash $Q/scripts/vm.sh put $OUT/policyd /data/lerobot/bin/
  bash $Q/scripts/vm.sh put $OUT/camd /data/lerobot/bin/
  bash $Q/scripts/vm.sh put $OUT/rogue /data/lerobot/bin/
  bash $Q/scripts/vm.sh put ~/qnx800/target/qnx/x86_64/usr/sbin/slm /data/lerobot/bin/  # not in the mkqnximage image
  bash $Q/scripts/vm.sh put $Q/scripts/target/kill-active-at /data/lerobot/bin/
  bash $Q/scripts/vm.sh put $Q/scripts/target/kill-loop /data/lerobot/bin/
  bash $Q/scripts/vm.sh ssh "chmod 755 /data/lerobot/bin/kill-active-at /data/lerobot/bin/kill-loop"
  echo deployed
fi
