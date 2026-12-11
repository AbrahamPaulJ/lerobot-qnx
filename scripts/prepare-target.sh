#!/bin/bash
# Spike: build ort_golden for QNX x86_64, boot a bigger VM, copy ORT libs + model, run the golden test on QNX.
set -e
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source ~/qnx800/qnxsdp-env.sh >/dev/null
mkdir -p ~/lerobot-qnx/golden ~/lerobot-qnx/bin
~/lerobot-env/bin/python - <<'PY'
import numpy as np, os
d = np.load(os.path.expanduser("~/lerobot-qnx/act.golden.npz"))
for k in ("image", "state", "actions"):
    d[k].astype("float32").tofile(os.path.expanduser(f"~/lerobot-qnx/golden/{k}.f32"))
print({k: d[k].shape for k in d})
PY
S=~/qnx-sysroot/usr
qcc -Vgcc_ntox86_64 -std=gnu11 -O2 -Wall -I$S/include/onnxruntime $Q/src/ort_golden.c $S/lib/libonnxruntime.so -lm -Wl,--allow-shlib-undefined -o ~/lerobot-qnx/bin/ort_golden
file ~/lerobot-qnx/bin/ort_golden
if [ "${REBUILD:-0}" = 1 ] || ! bash $Q/scripts/vm.sh ssh true 2>/dev/null; then
  bash $Q/scripts/vm.sh build; timeout 200 bash $Q/scripts/vm.sh start
fi
if ! bash $Q/scripts/vm.sh ssh 'test -f /data/lerobot/act.onnx' 2>/dev/null; then
  bash $Q/scripts/vm.sh ssh 'mkdir -p /data/lerobot/lib'
  cd ~/qnx-stage/usr/lib && tar -chf /tmp/ortlibs.tar --exclude='*.a' --exclude=cmake --exclude=pkgconfig --exclude='python*' .
  bash $Q/scripts/vm.sh put /tmp/ortlibs.tar /data/lerobot/
  bash $Q/scripts/vm.sh put ~/lerobot-qnx/act.onnx /data/lerobot/
  bash $Q/scripts/vm.sh put ~/lerobot-qnx/golden /data/lerobot/
  bash $Q/scripts/vm.sh ssh 'cd /data/lerobot/lib && tar -xf ../ortlibs.tar && rm ../ortlibs.tar'
fi
bash $Q/scripts/vm.sh put ~/lerobot-qnx/bin/ort_golden /data/lerobot/
bash $Q/scripts/vm.sh ssh 'cd /data/lerobot && LD_LIBRARY_PATH=/data/lerobot/lib ./ort_golden act.onnx golden'
