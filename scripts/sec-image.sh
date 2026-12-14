#!/bin/bash
# Build the QNX image with a security policy, in its own directory (~/qnxvm-sec), next to the plain image (~/qnxvm).
#
#   sec-image.sh develop   image with --secpol=develop: secpolgenerate runs on the target and records what every
#                          process type uses, without refusing anything. Used for the recording run
#                          (scripts/sec-record.sh), whose output becomes config/secpol/lerobot.secpol.
#   sec-image.sh secure    image with --secpol=secure and config/secpol/lerobot.secpol compiled into the boot image:
#                          procnto enforces it from the first process on.
#   sec-image.sh stage     copy ONNX Runtime, the model and the golden vectors to the running image's /data
#
# Both builds also set procnto -P 40 (local/snippets/options.lerobot): the highest priority a process may give
# itself without the priority ability becomes 39, below armd's control thread (50). On the plain image that
# ceiling is 63, which is the gap tests/test_secure.c printed on Dec 10.
# Every use of the image: QNXVM=~/qnxvm-sec scripts/vm.sh ... (and VM_MEM=2G QNXVM=~/qnxvm-sec scripts/vm-start-2g.sh).
set -e
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export QNXVM=${QNXVM:-~/qnxvm-sec}
KEY=~/.ssh/id_ed25519_qnxvm
source ~/qnx800/qnxsdp-env.sh >/dev/null
VM="bash $Q/scripts/vm.sh"

build() {  # build MODE [policy]
  mkdir -p $QNXVM/local/snippets && cd $QNXVM
  [ -f output/qemu.pid ] && kill "$(cat output/qemu.pid)" 2>/dev/null || true
  rm -f output/qemu.pid
  printf 'PROC_OPTIONS="-P %s"\n' "${NONROOT_PRIO:-40}" > local/snippets/options.lerobot
  local pol=none
  [ "$1" = secure ] && pol=$Q/config/secpol/lerobot.secpol
  mkqnximage --type=qemu --arch=x86_64 --noprompt --ssh-ident=$KEY.pub --cpu=4 --ram=4G --data-size=1500 \
    --macaddr=52:54:00:4a:bc:a0 --secpol=$1 --policy=$pol --build --force 2>&1 | tail -${TAIL:-8}
  grep -a -c . output/build/startup.sh >/dev/null
  echo "built: $QNXVM ($1, policy $pol)"; ls -la output/ifs.bin output/disk-qemu
}

stage() {
  $VM ssh 'mkdir -p /data/lerobot/lib /data/lerobot/bin /data/lerobot/config /data/lerobot/tests'
  (cd ~/qnx-stage/usr/lib && tar -chf /tmp/ortlibs.tar --exclude='*.a' --exclude=cmake --exclude=pkgconfig --exclude='python*' .)
  $VM put /tmp/ortlibs.tar /data/lerobot/
  $VM put ~/lerobot-qnx/act.onnx /data/lerobot/
  $VM put ~/lerobot-qnx/golden /data/lerobot/
  $VM ssh 'cd /data/lerobot/lib && tar -xf ../ortlibs.tar && rm ../ortlibs.tar; ls /data/lerobot'
  [ -f ~/lerobot-qnx/bin/ort_golden ] && $VM put ~/lerobot-qnx/bin/ort_golden /data/lerobot/
  DEPLOY=1 bash $Q/scripts/build-qnx.sh | tail -1
}

case "$1" in
  develop|secure) build $1 ;;
  stage) stage ;;
  *) echo "usage: sec-image.sh develop|secure|stage"; exit 2 ;;
esac
