# lerobot-qnx: design (working notes, Dec 8 to 10)

## Pieces
| Piece | Runs on | Priority | Role |
|---|---|---|---|
| `armd` (`src/armd.c`) | QNX 8 | control thread SCHED_FIFO 50; dispatch thread inherits callers' priority | 50 Hz control loop on a QNX timer pulse; owns `/dev/robot/arm0` (resource manager); takes chunks from policyd by message passing; rate-limits targets; holds the arm when no valid action exists; robot link over UDP |
| `policyd` (`src/policyd.c`) | QNX 8 | SCHED_RR 10 | loop: `ARM_GET_OBS` → camera frame → ONNX Runtime (exported LeRobot ACT) → `ARM_PUT_CHUNK` tagged with the observation tick |
| `robot_server.py` (`sim/`) | WSL host | - | MuJoCo ALOHA TransferCube; physics advances exactly one 20 ms tick per armd command (lockstep with QNX's clock); camera served from a separate process on a state copy; per-tick logs |
| `export_act.py` (`tools/`) | host | - | LeRobot ACT → one ONNX graph with normalisation inside (raw image + joints in, real joint targets out) |

Protocol: `src/lerobot_qnx.h` (private messages above `_IO_MAX`, UDP packets of 4-byte fields).

## Why these QNX mechanisms
- **Message passing, not shared memory**: policyd never touches the robot link; armd validates every chunk
  (episode, tick, length) in one place. Synchronous MsgSend also gives priority inheritance for free.
- **Resource manager**: the arm is a file. Operators and tests use `cat`/`echo`; the policy uses the same path with
  private messages. Permissions on the path are the access control.
- **Timer pulse + SCHED_FIFO**: the loop's period comes from the kernel, not from how long the policy takes.
- **Hold, don't guess**: if the newest chunk has no action for this tick (policy late, crashed, restarting), the
  arm holds its last target. A missing policy is a pause, not a crash.
- Done since: SLM restarts policyd ("Fault tolerance"); policyd denies and locks the process-manager abilities it
  does not need with `procmgr_ability()` (`src/lq_secure.h`, "Containment"). Until Dec 14 that was all (no secpol),
  with a known gap: a non-root policyd could raise its own priority up to 63 (procnto -P) and signal a process of
  the same user. Since Dec 14 the image enforces a security policy, starts `procnto -P 40` and runs the two
  policies as two users, which closes both: see "The final image (Dec 14)".

## Finding (host simulation, Dec 8): ACT is very sensitive to inference latency
Same exported model, same 50 seeds, TransferCube:

| Execution | Success |
|---|---|
| synchronous (sim waits for each inference), new chunk every 100 ticks | 38/50 (76%) |
| synchronous, new chunk every 25 / 50 ticks | 14/20 (70%) / 14/20 (70%) |
| asynchronous, 25-tick latency, latency-aligned | 2/50 (4%) |
| asynchronous, 25-tick latency, naive | 0/50 (0%) |
| asynchronous, 50-tick latency, latency-aligned | 1/50 (2%) |

Frequent chunk switching is not the problem; acting on observations that are 25 ticks old is.

**Fix: ACT temporal ensembling in armd, latency-aligned** (each chunk indexed from its own observation tick, all
chunks covering a tick averaged with weights exp(-0.01 i)), plus 4 vCPUs / 4 inference threads:

| Execution (host sim unless noted) | Success |
|---|---|
| async + ensembling, latency 25 / 30 / 35 / 40 / 45 | 15/20 (75%) / 11/20 (55%) / 0/20 / 0/20 / 0/20 |
| **QNX pipeline (armd ensembling, policyd 4 threads, VM 4 vCPU), seeds 1000 to 1049** | **37/50 (74%)** |
| host synchronous reference, same seeds | 38/50 (76%) |

QNX run (results/qnx_ensemble_50.json): mean latency 22.7 ticks (max 37.2), 168 held ticks over 50 episodes,
16 rate clamps, 101 robot-link timeouts (host-side Python jitter, ~2 per episode). 29 seeds succeed on both.
The latency cliff (~30 ticks) is the design constraint: keep policy latency under about 30 ticks or the task fails.

## Fault tolerance (Dec 8)
**Restart only** (one policyd under SLM; `kill -9` at tick ~100, in practice 100 to 119; `results/fault-restart-only/`): safety 20/20 (arm held
on average 189 ticks, never moved outside the envelope, SLM restarted policyd every time), but the task completed in
only **1/20** (same seeds without a fault: 14/20). Host control with the same ~190-tick outage and no QNX involved:
**3/20** (`results/host_L25_ensemble_outage.json`), mostly stuck at reward 2 (cube lifted, hand-over never happens).
So ACT does not recover well from a long pause mid-motion: a pause is safe, but it costs the task.

**Hot standby** (fix): two policyd under SLM (`policyd-a`, `policyd-b`), both with the model loaded. armd records the
sender of the newest chunk from the kernel's message info (`ctp->info.pid`) and reports it with the chunk age in
`ARM_GET_OBS`. A policyd computes only if it produced the newest chunk, if there is none, or if the newest chunk is
older than 60 ticks (normal maximum is about 2x latency, ~50; this was the rule until Dec 14, the current one
waits for 40 ticks without a chunk ARRIVING and armd names the first producer: "The final image (Dec 14)"). When the producer dies, the standby takes over before
the 100-tick chunk runs out, so the arm does not pause. SLM restarts the dead process, which comes back as standby.
First trial (seed 1002, kill at tick 105): standby took over at chunk age 60, 0 held ticks, SUCCESS at tick 371.
Hot-standby batch (20 seeds, `kill -9` of the producing policyd at tick ~100, in practice 100 to 117, `results/fault/`): standby took over
**20/20**, arm held **4 ticks in total** across all trials, SLM brought the second policyd back 20/20, task completed
**11/20** (same seeds without a fault: 14/20; restart only: 1/20).

### Measurement caveat: the kill trigger polls the target
`sim/fault_demo.py` triggers the kill from a shell loop on QNX that reads `/dev/robot/arm0` every 50 ms until the
kill tick (tick 100, about 2 s), so the kill lands a few ticks later: ticks 100 to 121 across the four kill
batches (mean 106 to 110, `kill_at` in each seed file). That loop competes with the policy for CPU, so if anything it makes the fault
results above slightly worse. While filming the video, a 20 ms loop (`scripts/target/kill-active-at`, since changed
to 250 ms) slowed the policy until its chunks arrived too late, and the task failed. Lesson: never poll the target
tightly while measuring.

## Servo bus (Dec 9)
armd `-B` drives both ALOHA arms over Dynamixel Protocol 2.0 (`src/dxl.c`), against an emulated bus
(`sim/servo_bus.py`, an independent Python implementation of the same protocol). Per tick: Sync Write goals
(9 servos per arm, shadows included), Sync Read present positions (7 per arm), then the simulator's time step.
The policy therefore sees the pose read at the start of the tick, in servo units (0.0015 rad steps).

Transport: QEMU's emulated 16550 carried 7 to 8 kB/s whatever baud was set (measured: 20 kB QNX -> host), and one
arm needs ~11 kB/s at 50 Hz (~215 bytes per tick). QEMU's `usb-serial` (FTDI, like ALOHA's U2D2) was not
enumerated by QNX's io-usb-otg on either qemu-xhci or piix3-usb-uhci, hot- or cold-plugged. So the emulated bus is
a TCP stream; on hardware `dxl_open` opens the serial device.

First 50-episode run over the bus: **21/50** (scored with the looser polled rule, see "Scoring" below), against 37/50 over UDP. armd's own counters showed why: ~3,200 servo
replies missed (2,146 bus timeouts on the left arm). Each miss leaves a joint's position stale. Cause: the
emulator's bus threads waited behind the physics thread for Python's GIL (default thread switch interval 5 ms)
and missed armd's 6 ms deadline; late replies then arrived during the next transaction (counted as bad packets,
and the source of the 0xbc "hardware error" bug: a late position reply taken for a hardware-error read, fixed by
draining stale input and checking reply lengths, regression test in `tests/test_dxl.c`). Fixes: switch interval
0.2 ms in the emulator, both arms' buses read in parallel, 8 ms bus timeout.

After the fixes: **35/50** over the buses (`results/qnx_bus_50.json`, strict scoring), against 37/50 over UDP, a
difference within run-to-run noise. About 1% of servo replies are still missed (3,164 over the 50 episodes, after
the in-tick retry), all from the emulator's timing; armd keeps the joint's last reading for that tick. All 13
seeds that fail over UDP also fail over the buses (15 failures there), so the failures are mostly the policy's,
not the bus's.

## Scoring (Dec 9)

`sim/run_episodes.py` decided each QNX episode from armd's status page, polled over ssh every ~0.5 to 1 s. It
stopped watching at tick 400 to ~540 and counted a success seen in that overshoot, while the host reference
(`sim/eval_host.py`) stops at exactly 400. Found while picking replay runs: insertion seed 1016 was scored a
failure and seed 1019 a success, though both completed after tick 400 (427 and 437).

`tools/rescore_strict.py` rescores from the simulator's per-tick logs (reward 4 before tick 400) and writes
`strict_success` into each result file; `run_episodes.py` now flushes the last log and runs it itself. Effect:
50-seed UDP run 37/50 (unchanged), servo buses 36 to **35/50** (seed 1023 at tick 401), insertion 3 to **2/20**
(seed 1019), SLM no-fault 7/10 (unchanged). The `kill -9` trials (`fault_demo.py`) and their host control
(`host_L25_ensemble_outage.json`) use a 900-tick budget throughout, so they compare with each other; their
"same seeds, no fault" baseline (14/20) is at 400 ticks.

## QNX baseline attempt, newest chunk only (Dec 11): not valid yet

`scripts/baseline-newest-chunk.sh` runs the servo-bus stack of `qnx_bus_servo_50.json` (same binaries, built Dec 9;
VM 1.5 GB, of which 1030 MB stayed free) with `armd -E` (newest chunk only, latency-aligned, no ensembling), then
the default armd in the same session as a reference (`REF=1`).

| Run (Dec 11, same session) | Strict | Reported | Mean latency | Held ticks | File |
|---|---|---|---|---|---|
| `armd -E`, newest chunk only | 8/50 | 9/50 | 36.6 ticks | 1967 | `invalid-2026-12-11/qnx_bus_servo_newest_50.json` |
| default armd, temporal ensembling | 6/50 | 10/50 | 38.6 ticks | 3050 | `invalid-2026-12-11/qnx_bus_servo_50_ref.json` |
| (Dec 10, default armd, idle PC) | 38/50 | 39/50 | 24.9 ticks | 61 | `qnx_bus_servo_50.json` |

Both Dec 11 runs sat past the ~30-tick latency cliff: the PC was busy (RAM nearly full, a second QEMU VM from
another project running on 2 cores), so the policy's chunks arrived about 12 ticks later on average (the table's
latency column) and ensembling's own result fell from 38/50 to 6/50. The pair therefore measures the slow PC, not
the design: it is NOT a baseline and is not quoted in the README. Rerun on an idle PC (no other VM, mean latency
~25 ticks) with `VM_MEM=1536M REF=1 scripts/baseline-newest-chunk.sh`; the result only counts if
the same-session reference comes back near 38/50.

## Insertion (Dec 9)

LeRobot's `act_aloha_sim_insertion_human` (peg into socket; LeRobot reports 20.6% over 500 episodes for this checkpoint, [model card](https://huggingface.co/lerobot/act_aloha_sim_insertion_human)), exported
with the same `tools/export_act.py` and selected with `ALOHA_TASK=gym_aloha/AlohaInsertion-v0`. Host: 4/20
synchronous (`results/host_insertion_sync.json`), 5/20 at 25 ticks latency with ensembling
(`host_insertion_L25_ensemble.json`). QNX 8 with servo buses, SLM and hot standby: **2/20**
(`results/qnx_insertion_20.json`). Chunk latency was ~30 ticks (cube: ~25), at the edge of the latency cliff, and
some episodes held the arm for up to 94 ticks waiting for a chunk. The task runs end to end on QNX; at 20 episodes
the three numbers are not distinguishable from each other or from LeRobot's figure.

## Int8 policy (Dec 9)

Goal: a shorter chunk delay, to move further from the latency cliff (~30 ticks) and close the gap between the QNX pipeline and the host reference on
insertion. `tools/quantize_act.py` quantises an exported ACT model with ONNX Runtime (static QDQ, per-channel int8
weights, uint8 activations), calibrating on real observations from float-policy rollouts (seeds 2000+) and checking
action error on other seeds (3000+). Host CPU times below only guide the choice; they are not QNX measurements.

| Variant | Size | Mean / p95 action error (rad) | Host ms per inference | Host cube success (sync, 50) |
|---|---|---|---|---|
| float (reference) | 138 MB | - | ~310-345 | 38/50 |
| all ops int8, MinMax, 6 calibration episodes | 35 MB | 0.020 / 0.34 | 121 | 29/50: too lossy |
| Conv only, MinMax, 3 calibration episodes | 99 MB | 0.0032 / 0.087 | 205 | **41/50** |
| Conv only, Percentile | 99 MB | 0.0041 / 0.105 | 224 | not run |

Quantising everything costs the task (the transformer and action head are sensitive; more calibration data even
made it worse, as MinMax ranges widen). Quantising only the ResNet-18 convolutions keeps task success (41/50 vs
38/50, within noise) at about 1.5x less host compute. Calibration memory: ONNX Runtime keeps every intermediate
tensor of every observation unless `CalibMaxIntermediateOutputs` is set (~3 GB for 240 camera images; now 8).

On the QNX VM (same servo-bus setup as the float run, `results/qnx_bus_int8_50.json`): the Conv-only model gives
the same actions as on the host (max difference 2.4e-07 over 1,400 values), but changes little end to end:

| Model | Strict success (400 ticks) | Chunk delay, mean / median (ticks) | Link timeouts / held per episode |
|---|---|---|---|
| float (`qnx_bus_50.json`) | 35/50 | 24.7 / 24.7 | 0.80 / 0.00 |
| int8 Conv-only (`qnx_bus_int8_50.json`) | 33/50 | 23.7 / 22.8 | 3.88 / 1.66 |

The delay dropped by about 2 ticks, not the ~8 the host compute suggested: inference is only part of the chunk
delay (camera frame transfer and queueing are the rest). The int8 run is not a clean comparison: the PC was in use
for other work during it (more link timeouts and held ticks), and the VM had 2 GB of RAM instead of 4 GB (the QNX
side had 1.6 GB free with both policies loaded). Four seeds succeeded only with float (1009, 1027, 1042, 1045), two
only with int8 (1015, 1041). Decision: the demo keeps the float model; int8 stays as a documented option.

## Motion smoothness and servo speed limits (Dec 9)

The site's replays show the arms snapping. Measured from the per-tick logs (one video frame per 20 ms tick, played
in real time): the largest joint move in one tick is 0.29 to 0.40 rad in the QNX replays, against at most 0.084
rad in LeRobot's own synchronous evaluation (host, seeds 1045 and 1004). Cause: a late chunk's target for "now"
can be 0.1 to 0.4 rad from where the arm is (worst when the first chunk arrives, ~tick 50, and when a restarted
policy takes over), and armd's per-tick limit was **0.25 rad/tick (12.5 rad/s)**. That limit was set early as a
backstop against broken model outputs, not from servo specs, which was a mistake. In the kill-all replay the
restarted policy took over at tick 375 with no blend from the held pose: the arm moved 0.40 rad in one tick, the
gripper opened, and MuJoCo's contact solver launched the cube through the table (cube z = -2.7 m in the log).

Real limits: the ViperX 300 arms of ALOHA use Dynamixel XM540-W270 (30 rpm no-load at 12 V = 0.063 rad/tick)
for waist, shoulder, elbow, forearm roll and wrist angle, and XM430-W350 (46 rpm = 0.096 rad/tick) for wrist
rotate and the gripper. The gripper value is in normalised units, so it keeps 0.25.

Host test (`sim/eval_host.py --max-step`, `--ramp`: on every takeover, blend from the current pose to the policy's
target over N ticks; 25-tick latency with ensembling models the QNX pipeline; outage 126-375 over 900 ticks models
kill -9 of both policies with SLM restart):

| Setting | Cube (50) | Kill-all analog (20) | Largest move per episode, median / worst (rad/tick) |
|---|---|---|---|
| sync, no limit (LeRobot reference) | 38/50 | - | 0.06-0.08 (2 seeds) |
| sync, servo limits | 38/50 | - | 0.074 / 0.128 |
| L25 ensemble, 0.25 limit (armd before Dec 9) | 35/50 | 1/20 | 0.198 / 0.321 (outage: 0.321 / 0.370) |
| L25 ensemble, 0.1 limit + 25-tick ramp | 34/50 | 4/20 | 0.120 / 0.171 |
| L25 ensemble, servo limits + 25-tick ramp | 34/50 | 5/20 | 0.112 / 0.129 |

Servo limits cost the policy nothing (38/50 sync either way; 34 vs 35 with latency, within noise) and halve the
worst snap. Moves still exceed the commanded limit (0.13 vs 0.063) because the simulated arm's position actuators
overshoot a step. Files: `results/host_l25_clamp025_50.json`, `host_l25_smooth_50.json`, `host_l25_servo_50.json`,
`host_sync_servo_50.json`, `host_l25_outage_{clamp025,smooth,servo}_20.json`.

**In armd since Dec 9** (`src/armd.c` `SERVO_STEP`, `-r` ramp, default 25 ticks; `-m` still sets one limit for all
joints): per-joint servo limits and the takeover ramp, `test_armd` 36/36 on QNX (sections 6 and 8).

## Rerun with the current armd (Dec 10)

Every QNX result above was measured with the first armd (one 0.25 rad/tick envelope, no takeover ramp).
`scripts/rerun-servo.sh` reran all of them with the current armd, same seeds and configurations, VM at 2 GB, idle
PC (log `results/rerun-servo.log`). The README reports these numbers; the sections above keep the
first-armd numbers as the record of how the design got here.

| Run (strict scoring; kill rows 900 ticks) | First armd | Current armd | Files (current) |
|---|---|---|---|
| QNX, UDP link, 50 seeds | 37/50 | 34/50 | `qnx_ensemble_servo_50.json` |
| QNX, servo buses, 50 seeds | 35/50 | **38/50** | `qnx_bus_servo_50.json` |
| QNX, seeds 1000-1019 of the UDP run, no fault | 14/20 | 14/20 | (same) |
| Restart only, `kill -9` at tick ~100 (100 to 119) | 1/20, held 189 ticks avg | **7/20**, held 139 avg | `fault-restart-only_servo/` |
| Host outage control (100:290, L25 ensemble) | 3/20 (no limit) | 11/20 (servo limits + ramp) | `host_L25_ensemble_outage_servo.json` |
| Hot standby, `kill -9` of the producer at tick ~100 (100 to 121) | 11/20, 4 held ticks total | **14/20**, 33 held ticks total | `fault_servo/` |
| Insertion, servo buses, 20 seeds | 2/20 | 0/20 | `qnx_insertion_servo_20.json` |

Run counters (sums over the run; mean of per-episode latency):

| Run | latency mean / worst ep (ticks) | held | clamped | link timeouts | loop overruns |
|---|---|---|---|---|---|
| UDP, first / current | 22.7 / 37.2, 24.5 / 28.5 | 168, 0 | 16, 638 | 101, 31 | 50, 0 |
| Servo buses, first / current | 24.7 / 27.5, 24.9 / 35.2 | 0, 61 | 67, 514 | 40, 43 | 0, 45 |
| Insertion, first / current | 31.4 / 41.8, 25.1 / 28.9 | 209, 31 | 301, 161 | 32, 17 | 0, 5 |

"Clamped" now counts every tick a joint hit its servo speed limit, so it rises by design. The 45 loop overruns on
the servo-bus run are not investigated yet (the first-armd bus run had 0; the bus run is the one most sensitive to
host load, and a bus wait that runs past the tick would show up here).

Reading: the cube numbers moved within run-to-run noise in both directions (UDP -3, buses +3; 11 of the 16 seeds
that fail over UDP also fail over the buses), so the speed limits do not cost the policy. The fault rows moved the
most. The ramp turns a restart from a snap into a blend, so restart-only went from 1/20 to 7/20 and hot standby
from 11/20 to 14/20, equal to the same seeds with no fault. The host control rose the same way (3 to 11/20), which
says the gain comes from the motion limits, not from QNX timing. Why the restart hold shortened (189 to 139 ticks)
is not measured; the VM now has 2 GB.

Insertion, per seed from the per-tick logs: the current armd reached reward 3 (peg and socket lifted and touching)
in 15/20 against 12/20, scored nothing in 2/20 against 6/20, held the arm 31 ticks against 209, but reached
reward 4 only in 2/20 (ticks 412 and 429) against 5/20 (two before tick 400). More episodes get further and fewer
finish in time; 0/20 against 2/20 is within noise at 20 episodes.

## Fresh-install test (Dec 10)

A judge clones the repo and follows the README, so we did exactly that: a new WSL distro (Ubuntu 24.04.5, a new
sudo user, nothing installed), QNX SDP 8.0 copied in as README step 0 (its licence needs a myQNX login), a fresh
`git clone`, then `scripts/setup.sh`, `scripts/up-slm.sh` and 10 episodes. Each failure was fixed in the repo and
the run repeated from a new clone.

| Found | Why it never showed on our machine | Fix |
|---|---|---|
| `python3 -m venv` fails: no `python3-venv` on a fresh Ubuntu 24.04 | installed long ago | setup.sh installs it |
| policy export fails: "operator torchvision::nms does not exist" (PyPI's torchvision next to the CPU torch) | our env predates it | `scripts/setup-lerobot-env.sh` pins every package; torch and torchvision from the CPU index |
| `vm.sh` fails: `~/qnxvm` and `~/.ssh` do not exist yet | they did | `vm.sh` creates them |
| the VM boots but gets no address: libvirt's default network not running | it was running | setup.sh starts it (and removes a stale `virbr0` that blocks it) |
| `tests/run-on-target.sh` fails with "set: -: invalid option", and setup still printed "Done" | the file had picked up Windows line endings from an edit on Windows that day | all files LF, `.gitattributes` keeps them LF in any checkout; setup.sh uses `set -o pipefail` |

After the fixes the whole path passes on the fresh install: armd 38/38, containment 22/22, Dynamixel 19/19, ONNX
parity 2.98e-7, then `up-slm.sh` and 10 episodes over the servo buses (5/10, in line with the 50-seed runs).
A final uninterrupted pass in another new distro, with all fixes in, ran clean from an empty distro to the
10 episodes and passed everything again.

## Containment of the policy process (Dec 10)

`src/lq_secure.h`, used by policyd once its model is loaded:
- `lq_lock_abilities()` denies and locks a list of process-manager abilities in the root and non-root domains:
  spawn, fork, setuid/setgid (and their spawn variants), signals to other users' processes, priority above the
  non-root ceiling, I/O privileges, interrupts, physical/special/peer memory, memory locking, executable and
  write+execute mappings, tracing and debugging other processes, the clock, reboot, power, path-space registration,
  run state, CPU mode, chroot.
- `lq_msgsend()`: `MsgSend` after `TimerTimeout` on the SEND and REPLY blocked states (250 ms in policyd).

armd locks its memory (`mlockall`) and puts a `TimerTimeout` on the control thread's wait for the timer pulse
(3 periods); both are on the status page (`rt` line) and checked by `test_armd`.

What the on-target test (`tests/test_secure.c`) found while this was written:
- **Denying everything (`PROCMGR_AID_EOL` with deny flags) made io-sock's `connect()` fail with EPERM.** policyd
  connects to its camera after loading the model, so it would never have computed a chunk. Hence a list.
- **Abilities do not cover a non-root process raising its own priority within the non-root range** (procnto -P,
  63 by default): user 1000 reached FIFO 60, above armd's 50, before and after the lock. The fix belongs in the
  image (a non-root ceiling below armd's priority) and is not done here; the test prints it.
- **`PROCMGR_AID_SIGNAL` governs other users' processes**: the two standby policies share a uid and can still
  signal each other. Running them under two uids would close that; not done (the image has one non-root user).
- **REPLY timeouts and `_NTO_CHF_UNBLOCK`**: on a channel with that flag (every resource manager's), a REPLY timeout
  only notifies the server and the sender waits for its answer. The SEND timeout always fires.

## Fault campaign (Dec 10)

`sim/fault_campaign.py` runs episodes on the live system (servo buses, two policyd under SLM), one fault each at a
random tick between 60 and 350, cycling four kinds: `kill -9` of the active policyd (on QNX, at the exact tick),
`kill -9` of both, a servo overload on a random servo of a random arm (torque off, operator `run` 1.5 s later), and
a silent bus for 0.5 s (operator `run` 1 s later). Checkpointed (`results/fault_campaign/episodes.jsonl`).
`tools/check_invariants.py` then checks every tick of every episode's log (`results/fault_campaign/summary.json`).

Run on the fresh-install system (QEMU VM with 4 GB, see "Fresh-install test"), 200 episodes:

| Fault (50 each) | Task done within 700 ticks | Held ticks | Standby takeover | Violations |
|---|---|---|---|---|
| kill the active policy | 31/50 | 7 in total | 45/50 (the other 5 finished on the dead policy's last chunk) | 0 |
| kill both policies | 32/50 | 7,015 (median 164 per episode) | 40/50 | 0 |
| servo overload | 27/50 | 67 | - | 0 |
| silent bus | 33/50 | 0 | - | 0 |

**0 violations in 110,391 control ticks**: speed (no command faster than the servo; largest step exactly 1.000x the
limit), frozen (no command change in HOLD/STOP/FAULT), caught (every bus fault reached FAULT, median 77 ticks in
FAULT for overloads, 73 for silence), operator (FAULT left only after `run`), cube (lowest z 0.012 m), restarted
(both policyd back after every kill). Measured, not an invariant: on 4 of the 110,391 ticks a servo's goal register
moved more than its limit in one tick (a Sync Write lost on the emulated bus, so the next carries two ticks).
Task success here uses a 700-tick budget and random fault times, so it is not comparable with the 400-tick rows.

How the checker was made trustworthy: it fails the Dec 9 kill-all log (the cube at z = -1318 m, steps 3.97x the
limit). Its first runs then found three things:
1. **armd snapped a rebooted servo**: after an overload the joint sags with torque off; `run` rebooted the servo
   and switched torque on with the old goal, a 0.21 rad jump in one tick (3.3x the limit; the Dec 10 site replay
   of the overload shows it). Fix (`src/armd.c` `bus_recover`): the rebooted joint's goal is set to its present
   position before torque on, and armd's held target follows, so the next takeover ramps from where the arm is.
2. **The first fix released a gripper**: it re-seated every servo, and a gripper squeezing the cube has a goal it
   cannot reach by design (1.98x step on the other arm). Now only rebooted joints are re-seated.
3. **The log recorded the servo goal, not armd's command**, so a lost Sync Write looked like an armd violation
   (1.29x). `sim/robot_server.py` now also logs `cmd_target`, and the invariants are checked on armd's commands.

## The final image (Dec 14)

Until Dec 14 the containment of the policy was the process's own doing (`lq_lock_abilities`). A process that is
compromised before it locks itself, or a build that forgets the call, is then not contained at all. The final image
moves the rule out of the process: a QNX security policy compiled into the boot image and enforced by the kernel.
Every number the README reports for the final image was measured on this image (`scripts/night-block.sh`, log `results/night/night.log`).

### How the policy was made: recorded, then cut down
1. `scripts/sec-image.sh develop` builds the image with `mkqnximage --secpol=develop`; `secpolgenerate` then watches
   every process type and writes down what it uses.
2. `scripts/sec-record.sh` makes the system do everything it legitimately does, once: start under SLM, run
   episodes, lose and regain each process (`kill -9` of the active policy, of both, of camd, of armd), servo-bus
   faults with the operator's `run`, the single-policy configuration, the on-target tests. The rogue test is NOT
   part of the recording, so nothing it tries can end up allowed.
3. The draft is kept unchanged as `config/secpol/generated.secpol`. `config/secpol/lerobot.secpol` is the policy in
   force: the draft with three hand-written sections, each marked `HAND-WRITTEN` (diff the two files to see exactly
   what a human decided). The system services of the stock image are the draft, untouched.
4. `scripts/sec-image.sh secure` builds the image with `--secpol=secure --policy=lerobot.secpol`. On it the policy
   is immutable (`secpol -Q` prints the policy id and "immutable") and there is no `/dev/secpolgenerate`.

The types: `lerobot_slm_t` (SLM: may start the three programs under their types and users), `armd_t` (as recorded:
its path, memory lock, priority up to 50, the network stack for the robot link), `camd_t` (as recorded), `policyd_t`
and `policyd_t__run` (below), `user_root_t` (the operator's root shell over ssh, see the limits).

### camd: why a second resource manager
policyd used to open the camera's TCP socket itself. Its type would then have needed a channel to the network stack,
and the servo buses are TCP in the simulation, so a policy with a network is a policy with a route to the servos.
`src/camd.c` owns the camera link, attaches `/dev/robot/cam0`, gives up root for good (uid 1002) and serves frames
by message (`CAM_GET_FRAME`). The learned process now has no network at all: it asks armd for joints and camd for a
frame, both by MsgSend with a kernel timeout. If camd dies SLM restarts it and policyd reopens the path.

### The run type
policyd starts as `policyd_t`: it may read files (its model and libraries) and map them. After the model is loaded
and one warm-up inference has run, it calls `lq_enter_run_type()` (`secpol_transition_type`) and becomes
`policyd_t__run`. That type's whole rule is two channels: armd and camd. No rule for the file system (yet see limit 1), no network stack, no serial
driver, no spawn, no executable mappings, no priority ability, no path registration, and no rule to change type
again, so there is no way back. It is identical to what the recording saw a healthy policyd use after start-up.
The warm-up inference is there for that reason: ONNX Runtime must have finished everything that needs a file or an
executable mapping before the switch.

### Two users and the priority ceiling
Both gaps named in "Containment of the policy process" are closed in the image, not in the process:
- **Two users.** SLM starts `policyd-a` as uid 1000 and `policyd-b` as uid 1001, so plain Unix permissions already
  stop one policy from signalling the other; the policy type has no signal ability on top.
- **`procnto -P 40`.** A process without the priority ability cannot go above the non-root ceiling, and abilities
  do not cover moves below it. With the default ceiling of 63 a policy could reach FIFO 60, above armd's control
  thread at 50. The image starts the kernel with `-P 40`, so the ceiling sits below armd.
- **`/dev/robot/arm0` is 0644, owner root.** Anyone may read the status page and send the policy messages (those
  need only a read-only open); the operator's commands (`reset`, `stop`, `run`) are writes and need root. Before,
  the path was 0666, so a policy could have written `run` after a FAULT.

### Malformed chunks
armd already refused chunks for the wrong episode, stale ones and ones from the future. It now also refuses, and
counts separately on the status page (`malformed`), a message that is not whole (says 100 actions, carries fewer),
an impossible length, and any value that is not a number. A whole, valid chunk that asks for violent motion is
accepted on purpose: the rate limit is the defence there, and the per-tick logs are checked for it.

### The standby rule, and what went wrong with the old one
The old rule (above, Dec 8): a policy computes if it produced the newest chunk, if there is none, or if the newest
chunk's observation is older than 60 ticks. On the final image it failed in two ways.
- **Both policies computed the first chunk.** "There is none" is true for both at the start of an episode. Two
  inferences at once share the same cores, so the chunk latency roughly doubled and went past the latency cliff
  (about 30 ticks), and episodes failed that should not have. It showed on the first runs of the secure image;
  why it had shown less before was not measured.
- **The age of an observation is the wrong clock.** A chunk's observation is already one latency old when it
  arrives, so "older than 60" mixed the producer's normal rhythm with its silence, and the margin to the end of a
  100-tick chunk depended on the latency of the day.

The current rule:
- **First chunk: armd arbitrates.** Before an episode has a chunk, armd names the first policy that asks as the
  producer and tells every asker that pid (`first_pid` in `src/armd.c`). If the named policy delivers nothing for
  60 ticks, the next asker is named. The pid comes from the kernel's message info, as before.
- **Takeover: 40 ticks without a chunk arriving.** `ARM_GET_OBS` now carries `quiet`, the ticks since the newest
  chunk ARRIVED at armd. A standby computes when `quiet` reaches 40 (`policyd -T`). A healthy producer delivers
  more often than that, and 40 leaves the standby one inference before the active chunk runs out. 32 was tried
  first and was too close to the producer's normal rhythm (standbys computed needlessly).

With both changes the chunk latency on the final image is close to what it was on the plain one (the README's average: 26.5 ticks, against 24.9 on Dec 10),
and the kill-loop test (`scripts/target/kill-loop`, `sim/kill_loop.py`) kills each new producer in turn to
exercise the takeover repeatedly inside one episode.

### The harness change
`reset` used to be sent on its own. If a policy was in the middle of an inference at that moment, its chunk for the
OLD episode came back after the reset, was refused, and the new episode's first chunk was late by that much (held
ticks near tick 100 in the first runs on this image). The harness now sends `stop`, waits, then `reset <seed>`
(`RESET` in `sim/run_episodes.py`, shared by the fault campaign and the kill loop). It also clears a FAULT left by
the previous episode and records that it did (`faults_cleared` in each result file), so one host stall cannot
poison the episodes after it. The first episode after bring-up is still slow (one episode of 50 in the reference).

### What the rogue test found
`tests/test_rogue.c` is built from policyd's own start-up: same binary path under SLM, same user, same type, real
model loaded, same switch to the run type. Then, during real episodes next to a working policy, it tries 12 ways
out, counted per vector (`sim/rogue_run.py`, `results/rogue/`). Six arms: the secure image with the self-lock,
without it (`-n`: the policy alone), and sending hostile chunks (`-H`); the same three on the image without a policy.
- Under the policy, 11 of 12 vectors were refused on every one of 993 tries, with or without the self-lock.
- **Reading a file was not refused** (0 of 993). See the limits.
- The control arm (no policy, no self-lock) shows what the vectors are worth: opening the serial port, starting a
  shell, raising priority above armd, mapping executable memory and reading a file all worked on every try. With
  the self-lock alone, the shell and the executable mapping are refused; the serial port and the priority are not.
  So the policy and `-P 40` are what refuse the serial port and the priority.
- On the image without a policy nothing in QNX forbids the TCP connection to the servo bus. The emulated bus serves
  one client, so nearly all of the rogue's connections there did not complete; that is our reading (the emulator being busy), not
  containment. The `errno` text stored per vector in the result files does not settle it: see RESULTS.md.
- Hostile chunks are armd's fence, not the policy's: the same result on both images (seven bad kinds refused every
  time, the violent one accepted, named as the rogue's and rate-limited, 0 invariant violations in the per-tick logs).
- A finding about the self-lock: on an image with a policy, a process whose type GRANTS an ability keeps it after
  `procmgr_ability(... DENY | LOCK)`: spawn and an executable mapping still worked from the operator's type after
  the lock. Under a policy the type decides. `tests/test_secure.c` therefore prints those three checks as a note
  on a policy image (20 counted checks there, 23 on the image without a policy).

### Stated limits
1. **`read_file`: the run type can still open a file its user may read (the test opens its model file, read-only).** The type has no channel to the
   file-system server in its rule, yet the open works. The cause is not established (the likely one: the
   connection the process already holds from start-up, when it read its model). Nothing secret is on the image and
   the type cannot write, but it is a way out that the policy was meant to close and does not.
2. **`user_root_t` is wide.** The operator's root shell over ssh is the test harness's way in (start, stop,
   `kill -9` for the fault tests, the on-target tests), so its type is widened by hand and confines nothing useful.
   A product image would not have that shell.
3. **No per-port rule.** secpol grants a channel to the network stack or not. armd and camd have it, and nothing
   in the policy says which address or port they may use. Keeping the learned process off the network entirely is
   the answer here; a rule per port would need a packet filter beside the policy.

### What did not work
- **Letting sshd's type hand out the policy types.** `secpolcompile` refuses a `settypeid` that would give the
  target abilities the source lacks. The operator's type therefore keeps the recorded two-block form, is widened
  only in its second block, and may switch only to `lerobot_slm_t` (`on -T lerobot_slm_t slm ...` in
  `scripts/up-slm.sh`); SLM hands out the rest.
- **Checking the priority ceiling from the operator's shell.** Its type has the priority ability up to 63, so a
  test run from there passes straight through `-P 40`. The ceiling is measured where it matters, from the rogue's
  type (`prio_above`).
- **Asking the kernel for the process's type name** to detect a policy image: `secpol_get_type_name` returned no
  name. The tests look for `/proc/boot/secpolpush` instead.
- **Takeover at 32 ticks**, and the old 60-tick age rule (above).
- **The fallback image was not needed.** The plan kept the plain image as the shipped one if the policy broke SLM
  or ONNX Runtime. Neither broke: the gate (secure image boots, SLM starts armd, camd and both policies, a
  10-episode run completes) passed, and the plain image is now only the control arm.

### Pre-registration
`faults/plan.json` (200 faults: kind, seed and tick of each, the pass rule, and the hashes of the checker, the
driver and the policy) was committed and pushed before the campaign ran, and `sim/fault_campaign.py --plan` refuses
to start unless the plan is committed, unmodified and on the remote. `preregistration.json` beside the results
records the plan's commit. The reference run's valid band (32 to 44 of 50) was written into the runner before the
run for the same reason: the block would have stopped, not been rerun, outside it.
