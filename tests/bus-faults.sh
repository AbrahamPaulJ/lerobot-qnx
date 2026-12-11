#!/bin/bash
# Servo-bus fault tests against the live system (robot_server with buses + armd -B under SLM, scripts/up-slm.sh).
# Injects faults into the emulated Dynamixel buses (UDP control port 7002) and checks armd's reaction on
# /dev/robot/arm0. Prints PASS/FAIL per check; exit code = number of failures.
Q="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VM="bash $Q/scripts/vm.sh"
fails=0
inject() { python3 -c "import socket,sys;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.settimeout(2);s.sendto(sys.argv[1].encode(),('127.0.0.1',7002));print('  inject:',sys.argv[1],'->',s.recv(64).decode().strip())" "$1"; }
status() { $VM ssh 'cat /dev/robot/arm0'; }
field() { sed -n "s/.*$1.*/&/p" | head -1; }
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }
episode() { $VM ssh "echo reset $1 > /dev/robot/arm0"; sleep "${2:-3}"; }

echo "== 1. 5% of servo replies lost: retries absorb it, no fault"
inject "left drop 0.05"; inject "right drop 0.05"
episode 1001 6
S=$(status)
echo "$S" | grep -E "^bus|mode" | sed 's/^/  /'
check "mode is not FAULT" '! echo "$S" | grep -q "mode FAULT"'
check "some replies were missed" 'echo "$S" | grep -q "servo replies missed [1-9]"'
inject "left clear"; inject "right clear"

echo "== 2. overload on the left elbow (servo 4): FAULT, hold, then 'run' reboots it"
episode 1002 3
inject "left overload 4"
sleep 1
S=$(status)
echo "$S" | grep -E "mode|fault" | sed 's/^/  /'
check "mode FAULT" 'echo "$S" | grep -q "mode FAULT"'
check "fault names servo 4 and overload" 'echo "$S" | grep -q "servo 4: hardware error 0x20 (overload)"'
T1=$(echo "$S" | sed -n "s/.*chunks accepted \([0-9]*\).*/\1/p")
sleep 2
S=$(status)
T2=$(echo "$S" | sed -n "s/.*chunks accepted \([0-9]*\).*/\1/p")
check "no chunks accepted while in FAULT ($T1 -> $T2)" '[ "$T1" = "$T2" ]'
$VM ssh 'echo run > /dev/robot/arm0'
sleep 3
S=$(status)
echo "$S" | grep -E "mode|fault" | sed 's/^/  /'
check "recovered: mode RUN or WAIT" 'echo "$S" | grep -q -E "mode (RUN|WAIT)"'
check "armd rebooted servo 4" '$VM ssh "grep -q \"servo 4 rebooted\" /tmp/armd.log"'

echo "== 3. right arm bus goes silent: FAULT after 5 ticks"
episode 1003 3
inject "right drop 1.0"
sleep 1
S=$(status)
echo "$S" | grep -E "mode|fault" | sed 's/^/  /'
check "mode FAULT" 'echo "$S" | grep -q "mode FAULT"'
check "fault names the right bus" 'echo "$S" | grep -q "right arm bus: no servo answered"'
inject "right clear"
$VM ssh 'echo run > /dev/robot/arm0'
sleep 2
S=$(status)
check "recovered after the bus came back" 'echo "$S" | grep -q -E "mode (RUN|WAIT)"'

echo "$fails failed"
exit $fails
