#!/bin/bash
# Restart the robot sim. Frees its ports first (UDP 7000/7002, TCP 7001 camera, TCP 7300/7301 servo buses),
# including an orphaned camera process.
pkill -f "[r]obot_server.py"
fuser -k 7000/udp 7002/udp 7001/tcp 7300/tcp 7301/tcp >/dev/null 2>&1
sleep 1; rm -f /tmp/robot.log
# the whole background job writes to the log (not to our stdout), so `robot-restart.sh | tail` returns
(cd "$(dirname "${BASH_SOURCE[0]}")/../sim" && exec setsid nohup ~/lerobot-env/bin/python robot_server.py) > /tmp/robot.log 2>&1 < /dev/null &
for i in $(seq 30); do grep -q "camera: tcp" /tmp/robot.log && break; sleep 1; done
grep -v "^robot: tick" /tmp/robot.log | tail -3
