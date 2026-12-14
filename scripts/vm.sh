#!/bin/bash
# QNX 8 x86_64 QEMU VM helper (WSL Ubuntu). Usage: vm.sh build|start|stop|ip|ssh [cmd]|put <file> [dest]
# QNXVM selects the image directory (default ~/qnxvm; the secure-policy image lives in ~/qnxvm-sec, scripts/sec-image.sh).
set -e
VM=${QNXVM:-~/qnxvm}; KEY=~/.ssh/id_ed25519_qnxvm
source ~/qnx800/qnxsdp-env.sh >/dev/null
mkdir -p $VM ~/.ssh && chmod 700 ~/.ssh   # a fresh host has neither (found by a fresh-install test, Dec 10)
[ -f $KEY ] || ssh-keygen -q -t ed25519 -N '' -C qnxvm -f $KEY
cd $VM
SSHO="-i $KEY -o UserKnownHostsFile=$VM/local/ssh-ident -o ConnectTimeout=5"
# one shared connection: each call then costs milliseconds instead of a ~1 s handshake (record_runs.sh polls ticks)
SSHO="$SSHO -o ControlMaster=auto -o ControlPath=/tmp/qnxssh-%r@%h -o ControlPersist=120"
case "$1" in
  build) mkqnximage --noprompt --stop >/dev/null 2>&1 || true
         mkqnximage --type=qemu --arch=x86_64 --noprompt --ssh-ident=$KEY.pub --cpu=${VM_CPUS:-4} --ram=${VM_RAM:-4G} --data-size=${VM_DATA_MB:-1500} --build --force | tail -3 ;;
  start) setsid nohup mkqnximage --noprompt --run=-h >/tmp/qnxvm-run.log 2>&1 < /dev/null &
         for i in $(seq 60); do a=$(arp -n | awk '$NF=="virbr0" && $3=="52:54:00:4a:bc:a0"{print $1}' | head -1); \
           [ -n "$a" ] && ssh $SSHO root@$a true 2>/dev/null && { echo "up: $a"; exit 0; }; sleep 2; done; echo "timeout"; exit 1 ;;
  stop)  mkqnximage --noprompt --stop ;;
  ip)    arp -n | awk '$NF=="virbr0" && $3=="52:54:00:4a:bc:a0"{print $1}' | head -1 ;;
  ssh)   shift; a=$(arp -n | awk '$NF=="virbr0" && $3=="52:54:00:4a:bc:a0"{print $1}' | head -1); ssh $SSHO root@$a "$@" ;;
  put)   a=$(arp -n | awk '$NF=="virbr0" && $3=="52:54:00:4a:bc:a0"{print $1}' | head -1); scp -r $SSHO "$2" root@$a:"${3:-/tmp/}" ;;
  *) echo "usage: vm.sh build|start|stop|ip|ssh [cmd]|put <file> [dest]"; exit 2 ;;
esac
