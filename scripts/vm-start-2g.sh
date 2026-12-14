#!/bin/bash
# Start the QNX VM like `mkqnximage --run=-h` does (same args as qemu/runimage), but with 2 GB guest RAM
# instead of 4 GB (VM_MEM=1536M for less), without touching the image options (changing OPT_RAM could trigger a rebuild that wipes /data).
VMD=${QNXVM:-~/qnxvm}; cd $VMD
# After a WSL restart libvirt may be down: virbr0 exists but no dnsmasq, so the guest never gets an IP.
pgrep -f 'dnsmasq.*libvirt' >/dev/null || { echo "NO DHCP on virbr0: run scripts/net-fix.sh as root (wsl -d Ubuntu -u root)"; exit 1; }
mkqnximage_stop() { [ -f output/qemu.pid ] && kill "$(cat output/qemu.pid)" 2>/dev/null; rm -f output/qemu.pid; }
mkqnximage_stop
rm -f output/qemu.out
setsid nohup qemu-system-x86_64 -smp 4 --enable-kvm --cpu host -m ${VM_MEM:-2G} \
  -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 \
  -netdev bridge,br=virbr0,id=net0 -device virtio-net-pci,netdev=net0,mac=52:54:00:4a:bc:a0 \
  -pidfile output/qemu.pid -nographic -kernel output/ifs.bin -serial file:output/qemu.out \
  -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
  >/tmp/qnxvm-run.log 2>&1 < /dev/null &
KEY=~/.ssh/id_ed25519_qnxvm
for i in $(seq 60); do
  a=$(arp -n | awk '$NF=="virbr0" && $3=="52:54:00:4a:bc:a0"{print $1}' | head -1)
  [ -n "$a" ] && ssh -i $KEY -o UserKnownHostsFile=$VMD/local/ssh-ident -o ConnectTimeout=5 root@$a true 2>/dev/null && { echo "up (${VM_MEM:-2G}): $a"; exit 0; }
  sleep 2
done
echo "timeout"; cat /tmp/qnxvm-run.log; exit 1
