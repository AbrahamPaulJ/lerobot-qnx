#!/bin/bash
# Stage ONNX Runtime for the QNX target (runtime libs) and a host sysroot (headers) from QNX's apk repo.
set -e
F="$(dirname "${BASH_SOURCE[0]}")/../tools/fetch_apks.py"
rm -rf ~/qnx-stage ~/qnx-sysroot
python3 $F --ver 8.0.5,8.0.3 --out ~/qnx-stage onnxruntime | tail -4
python3 $F --ver 8.0.5,8.0.3 --out ~/qnx-sysroot onnxruntime-dev | tail -2
du -sh ~/qnx-stage ~/qnx-sysroot
T=~/qnx800/target/qnx/x86_64
cd ~/qnx-stage/usr/lib
missing=0
for so in libonnxruntime.so.1.24.4 $(ls *.so.* 2>/dev/null); do
  for l in $(readelf -d "$so" 2>/dev/null | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p'); do
    [ -e "$l" ] || [ -e $T/lib/$l ] || [ -e $T/usr/lib/$l ] || { echo "MISSING $l (needed by $so)"; missing=1; }
  done
done | sort -u
