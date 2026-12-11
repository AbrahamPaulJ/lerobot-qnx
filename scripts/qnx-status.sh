#!/bin/bash
# Show the lerobot-qnx processes, SLM's log and the arm status page on the QNX VM.
bash "$(dirname "${BASH_SOURCE[0]}")/vm.sh" ssh '
pidin -f anpU | grep -E "slm|armd|policyd" | grep -v grep
echo "--- slm"; tail -4 /tmp/slm.log
for l in a b; do echo "--- policyd-$l"; grep -v Schema /tmp/policyd-$l.log | tail -3; done
echo "--- /dev/robot/arm0"; cat /dev/robot/arm0 2>&1 | head -4'
