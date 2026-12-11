#!/bin/bash
# Run as root: stop the VM, drop the stale virbr0 (no dnsmasq behind it), let libvirt recreate it with DHCP.
pkill -f '[q]emu-system-x86_64'; pkill -f '[r]obot_server.py'; sleep 2
ip link set virbr0 down 2>/dev/null; ip link delete virbr0 type bridge 2>&1 | tail -1
systemctl start libvirtd
virsh net-start default 2>&1 | tail -1
sleep 1
ps -eo pid,cmd | grep '[d]nsmasq' | cut -c1-90
ip -4 addr show virbr0 | grep inet
