#!/bin/bash
# One-command setup on an Ubuntu 24.04 host (WSL2 works), after QNX SDP 8.0 + mkqnximage are installed in ~/qnx800.
# Idempotent: re-running skips what is already done. Root steps use sudo.
# pipefail: a failing step inside "cmd | tail" must stop setup (a fresh-install test once printed "Done" after the
# on-target tests had failed).
set -eo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
R="$(cd "$D/.." && pwd)"
step() { printf '\n== %s\n' "$*"; }
die() { printf 'setup: %s\n' "$*" >&2; exit 1; }

step "1/7 QNX SDP"
[ -f ~/qnx800/qnxsdp-env.sh ] || die "QNX SDP 8.0 not found in ~/qnx800 (install it with QNX Software Center, see docs/SETUP.md)"
source ~/qnx800/qnxsdp-env.sh >/dev/null
command -v mkqnximage >/dev/null || die "mkqnximage missing: install com.qnx.qnx800.host.mkqnximage"
echo "ok: $(qcc -V 2>&1 | head -1)"

step "2/7 host packages: QEMU, KVM, the virbr0 bridge, Python venv"
if ! command -v qemu-system-x86_64 >/dev/null || ! command -v arp >/dev/null || ! python3 -c "import ensurepip" 2>/dev/null; then
  sudo apt-get update -qq
  # python3-venv: a fresh Ubuntu 24.04 has python3 but not ensurepip, so "python3 -m venv" fails without it
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq qemu-system-x86 libvirt-daemon-system bridge-utils \
    net-tools psmisc python3-venv
fi
[[ " $(id -nG) " == *" kvm "* ]] || { sudo usermod -aG kvm,libvirt "$USER"; echo "added $USER to kvm,libvirt: log out and in (WSL: wsl --shutdown), then re-run"; exit 0; }
[ -u /usr/lib/qemu/qemu-bridge-helper ] || sudo chmod u+s /usr/lib/qemu/qemu-bridge-helper
grep -qs '^allow virbr0' /etc/qemu/bridge.conf || { sudo mkdir -p /etc/qemu; echo "allow virbr0" | sudo tee -a /etc/qemu/bridge.conf >/dev/null; }
# libvirt's default network gives the VM its address (dnsmasq on virbr0). It is not always running: after a WSL
# restart, or when a stale virbr0 without dnsmasq is left behind, the VM boots but never gets an IP.
net_active() { local s; s=$(sudo virsh net-info default 2>/dev/null || true); [[ $s =~ Active:[[:space:]]+yes ]]; }
if ! net_active; then
  sudo virsh net-start default >/dev/null 2>&1 || { sudo ip link delete virbr0 type bridge 2>/dev/null || true; sudo virsh net-start default >/dev/null; }
fi
sudo virsh net-autostart default >/dev/null 2>&1 || true
net_active || die "libvirt's default network (virbr0) will not start: see docs/SETUP.md"
echo ok

step "3/7 host Python (PyTorch CPU, LeRobot, gym-aloha, ONNX Runtime) in ~/lerobot-env"
[ -x ~/lerobot-env/bin/python ] && ~/lerobot-env/bin/python -c "import lerobot, torchvision, onnxruntime" 2>/dev/null \
  || bash "$D/setup-lerobot-env.sh"

step "4/7 export the LeRobot ACT policy to ONNX"
mkdir -p ~/lerobot-qnx
[ -f ~/lerobot-qnx/act.onnx ] || (cd ~/lerobot-qnx && ~/lerobot-env/bin/python "$R/tools/export_act.py" --out act.onnx)

step "5/7 ONNX Runtime for QNX from repo.oss.qnx.com"
[ -f ~/qnx-stage/usr/lib/libonnxruntime.so.1 ] && [ -d ~/qnx-sysroot/usr/include/onnxruntime ] || bash "$D/stage-ort.sh"

step "6/7 QNX VM (mkqnximage, 4 vCPU, 4 GB) + libraries + model + golden test"
if bash "$D/vm.sh" ssh 'test -f /data/lerobot/act.onnx' 2>/dev/null; then echo "VM up and staged"
else REBUILD=1 bash "$D/prepare-target.sh"; fi

step "7/7 build, deploy, on-target tests"
DEPLOY=1 bash "$D/build-qnx.sh" | tail -1
bash "$R/tests/run-on-target.sh" 2>&1 | grep -v "Schema error" | tee "$R/results/tests_on_target.txt" | tail -3

printf '\nDone. Start it:  scripts/up-slm.sh   then:  python3 sim/run_episodes.py --episodes 10\n'
