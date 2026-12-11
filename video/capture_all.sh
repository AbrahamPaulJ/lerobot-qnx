#!/bin/bash
# Film the live parts: two real QNX terminal sessions, each during a real episode whose per-tick log is the replay.
V="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VM="bash $V/../scripts/vm.sh"
for s in status failover; do
  python3 $V/term_capture.py $s $V/captures/$s.json
  sleep 8                                            # let the episode run on (the replay continues past the terminal)
  $VM ssh "echo reset 0 > /dev/robot/arm0"           # closes the episode so the robot writes its log
  sleep 3; ls -t $V/../results/episodes/*.npz | head -1 > $V/captures/$s.episode
  echo "$s -> $(cat $V/captures/$s.episode)"
done
$VM ssh "echo stop > /dev/robot/arm0"
