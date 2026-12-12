# lerobot-qnx

**Run Hugging Face LeRobot policies on QNX 8, with a real-time loop that keeps the robot safe when the AI is slow,
late or dead.**

![The active policy process is killed with kill -9 mid-task; the hot standby takes over and the arm finishes the hand-over](docs/media/failover.gif)

*A real QNX run (seed 1004, `results/demo_seed1004.json`), replayed from its per-tick log: at 2.5 s (tick 126) the
active policy process gets `kill -9`; the standby policy takes over, the arm keeps working, and SLM restarts the dead process as the new standby.*

**Replay site: [lerobot-qnx.longtail-apps.workers.dev](https://lerobot-qnx.longtail-apps.workers.dev)**: six recorded QNX
runs (a normal run, `kill -9` of the active policy, `kill -9` of both, a servo overload, a run that fails, a second
policy), each with armd's own per-tick telemetry next to the video. Built by `tools/build_site.py` from the logs in
`results/episodes/selected/`; deployed with `site/cloudflare/deploy.ps1`.

**Demo video (2:29): YOUTUBE_URL_PLACEHOLDER** · **Code: [github.com/AbrahamPaulJ/lerobot-qnx](https://github.com/AbrahamPaulJ/lerobot-qnx)**

A pretrained LeRobot ACT policy (`lerobot/act_aloha_sim_transfer_cube_human`) picks up a cube with one arm of a
simulated ALOHA robot and hands it to the other. The policy runs on **QNX 8** inside a normal-priority process;
a **50 Hz controller at SCHED_FIFO priority 50** owns the arm; they talk only through **QNX message passing** on a
**resource manager** (`/dev/robot/arm0`); two policy processes run as **hot standbys** under **SLM**, so killing the active one does not stop the arm.

## At a glance

| | |
|---|---|
| Category | Robotics & Medical |
| Target | QNX SDP 8.0 (patchset 8.0.6), x86_64, QEMU/KVM (built with `mkqnximage`) |
| Host | Ubuntu 24.04 (WSL2 on Windows 11 works) |
| Toolchain | `qcc` (gcc_ntox86_64), ONNX Runtime 1.24.4 from QNX's own package repo (`repo.oss.qnx.com`) |
| Task success on QNX | **38/50**, joints over two emulated Dynamixel servo buses: the same as the offline reference (38/50) ([`results/qnx_bus_servo_50.json`](results/qnx_bus_servo_50.json)) |
| Kill the active AI process | standby took over **20/20**; task done 14/20 within 900 ticks (same seeds, no fault: 14/20 within 400) ([`results/fault_servo/`](results/fault_servo/)) |
| 200 random faults | **0 safety violations** in 110,391 control ticks, every tick checked ([`results/fault_campaign/summary.json`](results/fault_campaign/summary.json)) |
| Tests on the QNX target | **79 checks** (armd 38, lockdown 22, servo protocol 19); the ONNX policy on QNX matches PyTorch to 3e-7 ([`results/tests_on_target.txt`](results/tests_on_target.txt)) |
| QNX mechanisms | 9, each with its file: resource manager, message passing, timer pulse + SCHED_FIFO, priority-inheriting mutex, sender identity from the kernel, SLM, process-manager abilities, `TimerTimeout`, `mlockall` ([How it works](#how-it-works)) |
| Run it | `scripts/setup.sh && scripts/up-slm.sh && python3 sim/run_episodes.py --episodes 10` (QNX SDP installed first; from a new Ubuntu 24.04 user this ran clean to the 10th episode in 20 minutes, [Quick start](#quick-start)) |

## For judges: five minutes

1. **10 s:** the GIF above, a real QNX run: the active policy process gets `kill -9` at tick 126 and the standby takes over.
2. **2:29:** the demo video. The arm at 0:19; the live QNX system (`pidin`, `cat /dev/robot/arm0`) at 0:47; `kill -9` of the active policy on the target at 1:16; the same run replayed from its per-tick log at 1:31.
3. **1 min:** the [replay site](https://lerobot-qnx.longtail-apps.workers.dev), run "Active policy killed": the video and armd's own per-tick telemetry side by side. A run that fails is included.
4. **1 min:** the evidence: [`results/tests_on_target.txt`](results/tests_on_target.txt) (79 on-target checks), [`results/fault_campaign/summary.json`](results/fault_campaign/summary.json) (200 faults, 0 violations), and the [Results](#results-all-measured) table, where each row names its file.
5. **Code:** the table in [How it works](#how-it-works) gives the file and function for every QNX mechanism, and what shows it working.

**Contents:** [Who it is for](#who-it-is-for) · [What it shows](#what-it-shows) · [Results](#results-all-measured) · [How it works](#how-it-works) · [What armd guarantees](#what-armd-guarantees-checked-on-every-tick) · [Servo bus](#the-servo-bus) · [On-target tests](#on-target-tests) · [Quick start](#quick-start) · [Path to hardware](#prototype-status-and-the-path-to-hardware) · [Documentation](#documentation)

## Who it is for

- **Teams putting learned policies on robots that must stay safe.** The AI runs as an unprivileged, locked-down
  process; a 50 Hz controller owns the arm, holds it when the AI is late and switches to a hot standby when the AI
  dies. The pattern is not tied to one model: the peg-insertion policy runs on the same armd, policyd and SLM
  configuration by swapping the model file.
- **QNX's robotics roadmap.** LeRobot is being packaged for QNX in qnx-ports, where its pull request carries the
  `high` priority label ([qnx-ports/aports#846](https://github.com/qnx-ports/aports/pull/846)). That work brings the
  Python stack over; this entry covers what comes next, running such a policy on QNX without letting it put the
  robot at risk. Here the policy is exported to ONNX and runs on ONNX Runtime from QNX's own package repo. Two issues
  it hit in that ONNX Runtime package are [filed upstream](#issues-filed-upstream).
- **Anyone learning QNX.** The [codelab](docs/codelab/lerobot-policy-on-qnx.md) builds the same system step by step.

## What it shows

1. **A LeRobot policy runs on QNX today.** QNX's port of the LeRobot Python stack is waiting on Rust crates; this
   path does not need it. The policy is exported to one ONNX graph (normalisation included) and runs through
   ONNX Runtime's C API. On QNX its output matches PyTorch to 3e-7.
2. **Learned policies break when you bolt them onto a real-time loop naively, and the QNX design fixes it.**
   In our measurements the same policy succeeds 76% of the time when the simulator waits for every inference,
   but only 0 to 4% when it runs asynchronously beside a 50 Hz loop with 25 ticks (half a second) of inference latency, set in the host simulator.
   `armd` indexes every action chunk from the tick its observation was taken at and blends overlapping chunks
   (ACT temporal ensembling), and limits every joint to its servo's real speed: **with the joints driven over two
   emulated Dynamixel servo buses, the QNX pipeline succeeds 76% of the time (38/50), the same as the offline
   reference (38/50)**.
3. **A dead AI does not stop the robot.** With one policy process, `kill -9` mid-task is safe (the controller
   holds the arm and SLM restarts the policy), but the task survives the ~3-second pause only 7 times in 20.
   The same pause costs the task in the host simulator too (11/20), so this is how ACT behaves after a stop
   mid-motion, not a QNX problem. So lerobot-qnx runs **two policy processes as hot standbys**: armd learns which
   process sent each chunk from the kernel's message info, the standby waits with its model loaded, and takes
   over when the newest chunk gets old. **Killing the active policy shortly after tick 100 of every episode (ticks
   100 to 121): standby took over 20/20, the arm paused 33 ticks in total across all 20 episodes, and the task completed 14/20 within 900 ticks, as many as
   on those seeds with no fault (14/20 within 400 ticks)**. SLM brought the killed process back as the new standby 20/20.
4. **Safety holds under 200 random faults, checked on every tick.** `sim/fault_campaign.py` ran 200 episodes, each
   with one fault at a random tick (kill the active policy, kill both, a servo overload, a silent bus; 50 each), and
   `tools/check_invariants.py` checked all 110,391 control ticks of their logs: **0 violations**. No command moved a
   joint faster than its servo, nothing moved while armd held or was faulted, every bus fault was caught, FAULT was
   left only after the operator's `run`, the cube never left the table, and SLM restarted every killed policy.
   Writing that check found a real bug first: after a servo overload, armd's recovery snapped the sagged joint back
   at 3.3x its servo's speed. It is fixed, and the check now proves it stays fixed.
5. **The AI process is locked down.** Once its model is loaded, policyd denies and locks the QNX process-manager
   abilities it does not need (spawn, fork, setuid, executable mappings, I/O, physical memory; `src/lq_secure.h`),
   and every message it sends armd carries a kernel timeout (`TimerTimeout`). armd locks its memory and watches its
   own timer pulse. 79 checks run on the QNX target (`tests/run-on-target.sh`): armd 38, the lockdown 22 (spawning
   and executable mappings shown to work before the lock and fail after it), the servo protocol 19.

## Results (all measured)

Host rows have no armd. QNX rows were run twice: with armd's first motion limit (one 0.25 rad/tick envelope for
every joint, a backstop against broken model output) and with the current armd (each joint limited to its
Dynamixel servo's real speed, 0.063 or 0.096 rad/tick, and a 25-tick blend whenever a policy takes over). The
first limit let the arm snap up to 0.40 rad in one tick, which in the simulator could throw the cube
(`docs/DESIGN.md`, "Motion smoothness").

| Configuration | Success (cube hand-over unless noted) | First armd (0.25 envelope) | Source (`results/`) |
|---|---|---|---|
| Host, synchronous (simulator waits for each inference), the reference | 38/50 (76%) | | `host_sync.json` (current limits: `host_sync_servo_50.json`) |
| Host, asynchronous, 25-tick latency, newest chunk only | 2/50 (4%) | | `host_L25_aligned.json` |
| Host, asynchronous, 25-tick latency, naive chunk start | 0/50 (0%) | | `host_L25_naive.json` |
| Host, asynchronous + ensembling, latency 25 / 30 / 35 ticks | 15/20 / 11/20 / 0/20 | | `host_L25_ensemble.json`, `host_L30_ensemble.json`, `host_L35_ensemble.json` |
| **QNX 8 pipeline (armd + policyd, UDP robot link), same 50 seeds** | **34/50 (68%)** | 37/50 | `qnx_ensemble_servo_50.json` (first: `qnx_ensemble_50.json`) |
| **QNX 8, joints over two emulated Dynamixel servo buses (`armd -B`), same 50 seeds** | **38/50 (76%)** | 35/50 | `qnx_bus_servo_50.json` (first: `qnx_bus_50.json`) |
| QNX 8, seeds 1000 to 1019 with no fault (from the 50-seed UDP run, 400 ticks) | 14/20 | 14/20 | seeds 1000 to 1019 of `qnx_ensemble_servo_50.json` (first: `qnx_ensemble_50.json`) |
| QNX 8, one policyd, `kill -9` at tick ~100 (100 to 119; SLM restart only) | 7/20 (arm safely held 139 ticks on average) | 1/20 (189 on average) | `fault-restart-only_servo/` (first: `fault-restart-only/`) |
| Host, same ~190-tick policy outage, no QNX, same motion limits as armd | 11/20 | 3/20 (no motion limit) | `host_L25_ensemble_outage_servo.json` (`host_L25_ensemble_outage.json`) |
| **QNX 8, hot standby, `kill -9` of the active policyd at tick ~100 (100 to 121)** | **14/20 (standby took over 20/20, 33 held ticks in total)** | 11/20 (4 held ticks) | `fault_servo/` (first: `fault/`) |
| Second policy, peg insertion: host synchronous / host 25-tick latency + ensembling / QNX 8 with servo buses | 4/20 / 5/20 / 0/20 | QNX 2/20 | `host_insertion_sync.json`, `host_insertion_L25_ensemble.json`, `qnx_insertion_servo_20.json` (first: `qnx_insertion_20.json`) |
| **QNX 8, fault campaign: 200 random faults (4 kinds x 50), every control tick checked** | **0 safety violations in 110,391 ticks**; task done within 700 ticks: kill one 31/50, kill both 32/50, servo overload 27/50, silent bus 33/50 | (run once, current armd) | `fault_campaign/summary.json` |

The second policy (`lerobot/act_aloha_sim_insertion_human`, peg into socket) shows that the QNX side is not tied to
one model: it runs on the same armd, policyd and SLM configuration by swapping the model file, with no code change
(`MODEL=insertion.onnx scripts/up-slm.sh`). Its success rate is the policy's own: LeRobot reports 20.6% over 500 episodes for this
checkpoint ([model card](https://huggingface.co/lerobot/act_aloha_sim_insertion_human)), and it scores about the same on the host.

Success means the task completed (reward 4) within the first 400 ticks (8 s), the episode length of the host
reference. QNX runs are scored from the robot simulator's per-tick logs (`tools/rescore_strict.py`), not from the
status page polled over ssh, which stops ~10 to 140 ticks late. The four `kill -9` rows and their host control give
900 ticks to every episode, because a policy restart pauses the arm for about 3 s (current armd:
139 ticks = 2.8 s on average). The kill lands between ticks 100 and 121, not exactly at 100, because the trigger
polls the target (`docs/DESIGN.md`). With 20 episodes per row, differences of a few episodes are within noise.

Raw data: `results/*.json` (each row above names its file). The per-tick logs of the six replay-site runs are in
`results/episodes/selected/`; the other per-tick logs, including the fault campaign's, are not committed, and
`results/fault_campaign/episodes.jsonl` keeps one record per campaign episode. Every comparison in this table is
between configurations of our own software (with or without armd, ensembling, the hot standby, the servo limits) or
against the policy's own offline reference on the host; none is a measurement of QNX. Timings are of our own
software (chunk latency in control ticks).

## How it works

```
        QNX 8 (QEMU)                                              host (Ubuntu / WSL2)
 ┌────────────────────────────────────────────────┐        ┌──────────────────────────────┐
 │ policyd  (SCHED_RR 10, uid qnxuser)             │  TCP   │ camera (MuJoCo render)        │
 │   ONNX Runtime C API, LeRobot ACT              ◄├────────┤                               │
 │   open("/dev/robot/arm0")                       │        │                               │
 │   MsgSend(ARM_GET_OBS)  MsgSend(ARM_PUT_CHUNK)  │        │                               │
 │            │ message passing ▲                  │        │                               │
 │ armd       ▼                 │                  │ 2 × TCP│ servo buses: 2 arms × 9       │
 │   resource manager /dev/robot/arm0  (cat/echo)  │Dynamixel│ emulated X-series servos      │
 │   control thread SCHED_FIFO 50, timer pulse  ───┼───────►│ goal / present position       │
 │   latency-aligned ensembling, hold, rate clamp  │◄───────┤ (sim/servo_bus.py)            │
 │   servo-bus driver (src/dxl.c), FAULT handling  │  UDP   │ robot: ALOHA TransferCube     │
 │                                                 │ 50 Hz  │ physics advances one 20 ms    │
 │                                              ───┼───────►│ tick per command (lockstep)   │
 │ slm: starts armd, then policyd; restarts policyd│        │ per-tick logs → replay video  │
 └────────────────────────────────────────────────┘        └──────────────────────────────┘
```

| QNX mechanism | Where | Why | Shown by |
|---|---|---|---|
| Resource manager | `src/armd.c` `io_read`/`io_write`, `resmgr_attach` | the arm is a file: `cat /dev/robot/arm0` is the status page, `echo stop > /dev/robot/arm0` is the e-stop | `echo stop` refuses chunks and holds the arm (`test_armd` part 7); the status page at 0:47 in the video |
| Native message passing | `src/armd.c` `policy_msg` (`message_attach`), `src/policyd.c` `MsgSend` | the policy never touches the robot link; every chunk is validated in one place; the receiver inherits the sender's priority | stale, wrong-episode and future chunks refused (`test_armd` part 4) |
| Timer pulse + SCHED_FIFO | `src/armd.c` `control_thread` (`timer_create`, `SIGEV_PULSE_INIT`, `MsgReceivePulse`) | the 50 Hz period comes from the kernel, not from how long inference takes | zero loop overruns in the 45-tick on-target test (`test_armd` part 9); longer runs in QEMU count some (`docs/DESIGN.md`) |
| Priority-inheriting mutex | `src/armd.c` `g.lock` | the dispatch thread never blocks the control loop for long | no separate test |
| Sender identity from the kernel | `src/armd.c` `policy_msg` (`ctp->info.pid`), `src/policyd.c` hot-standby check | armd knows which process produced the newest chunk without trusting the message; the standby takes over when that producer goes quiet | standby took over 20/20 (`results/fault_servo/`) |
| SLM | `config/lerobot.slm.xml` | ordered start (armd before the policies), two policyd hot standbys, automatic restart, policyd runs as unprivileged `qnxuser` | restarted the killed policy 20/20; 0 `restarted` violations in 200 faults |
| Servo-bus driver | `src/dxl.c`, `src/armd.c` `bus_*` | the arm's joints are driven the way ALOHA drives them: Dynamixel Protocol 2.0, Sync Write goals and Sync Read positions every tick; a silent bus or a servo hardware error puts the arm in FAULT | 38/50 on QNX; 19 protocol checks; every injected bus fault caught in the 200-fault campaign (`caught` 0) |
| Process-manager abilities, locked | `src/lq_secure.h` `lq_lock_abilities`, called by `src/policyd.c` after the model loads | the least trusted process gives up spawn, fork, setuid, executable mappings, I/O and physical memory for good; `tests/test_secure.c` shows spawning and executable mappings working before the lock and failing after | 22 checks: spawning and executable mappings work before the lock and fail after, the lock cannot be undone, and what policyd needs still works |
| Kernel timeouts (`TimerTimeout`) | `src/lq_secure.h` `lq_msgsend`; `src/armd.c` `control_thread` | policyd never waits forever on armd; armd's control loop counts any timer pulse that is 3 periods late (status page `rt` line) | `test_secure` part 5 |
| Locked memory (`mlockall`) | `src/armd.c` `main` | no page fault inside a control tick; the status page shows `memory locked yes` | `test_armd` part 9 |

### On the QNX target

Real commands and output from the target, captured for the video on Dec 10 (`video/captures/failover.json`); four of
its seven commands are shown, the `pidin` column spacing is shortened and the inference-time field is cut.

```
# /data/lerobot/bin/kill-active-at 150
tick 154: kill -9 3629081 (the active policyd)
# pidin -f anpU | grep -E "policyd" | sort -u
 3629079 data/lerobot/bin/policyd   10r   1000
 3993621 data/lerobot/bin/policyd   10r   1000
# tail -1 /tmp/slm.log
slm: Component 'policyd-b' (pid 3629081) terminated by uncaught signal 9
# cat /dev/robot/arm0 | head -4
lerobot-qnx armd   episode 3   tick 479 (9.58 s)   mode RUN
policy : chunks accepted 14, refused 2; latency 26 ticks (avg 28.1); chunk age 28/100; ensemble 3; producer pid 3629079 (switches 1)
safety : held 0 ticks; rate-clamped 6 joint steps; robot-link timeouts 1; loop overruns 0
task   : reward 4 (best 4) SUCCESS
```

The active policy (3629081) is killed at tick 154; the standby (3629079) is now the producer; SLM has started a new
standby (3993621, user 1000); the task completes.

## What armd guarantees (checked on every tick)

| # | Rule | Enforced in (`src/armd.c`) | Checked by (`tools/check_invariants.py`) | 200-fault campaign |
|---|---|---|---|---|
| 1 | No command moves a joint faster than its servo (0.063 / 0.096 rad per tick; gripper 0.25 normalised) | `control_step` | `speed` | 0 violations |
| 2 | Nothing moves while armd holds, is stopped or is faulted | `control_step` (WAIT, STOP or FAULT: hold) | `frozen` | 0 |
| 3 | Every bus fault (servo overload, silent bus) puts the arm in FAULT | `control_step`, `enter_fault` | `caught` | 0 |
| 4 | FAULT is left only after the operator writes `run` | `io_write` (`run` sets `clear_fault`), `control_thread` (clears it), `do_reset` (keeps it) | `operator` | 0 |
| 5 | The cube never goes through or off the table | outcome of rules 1 to 4 | `cube` | 0 |
| 6 | SLM brings back every killed policy | `config/lerobot.slm.xml` | `restarted` | 0 |

110,391 control ticks in [`results/fault_campaign/summary.json`](results/fault_campaign/summary.json). Rules 1 and 2
also have on-target unit checks (`test_armd` parts 6, 3 and 7); rules 3 and 4 are checked on the live system by
`tests/bus-faults.sh`.

## The servo bus

ALOHA, the robot the policy was trained on, moves each arm with nine Dynamixel X-series servos on one 1 Mbps bus
(waist, shoulder and its shadow, elbow and its shadow, forearm roll, wrist angle, wrist rotate, gripper). With `-B`,
armd drives exactly that: every 20 ms it sends one Sync Write of goal positions to each arm and one Sync Read of
present positions back, in raw servo units (4096 per turn), with the gripper mapped through ALOHA's own constants.
`src/dxl.c` is a plain-C Protocol 2.0 implementation (packets, byte stuffing, CRC-16, ping, read, write, reboot,
sync read and write). It is checked against the Robotis manual's reference packet on the QNX target.

The servos are emulated by `sim/servo_bus.py`, a separate implementation of the same protocol written from the
spec, so each side checks the other. They have the control-table fields armd uses, reply with 1 Mbps wire timing,
and can be made to fail:

| Fault (injected on the emulated bus) | What armd does | Test |
|---|---|---|
| 5% of servo replies lost | retries the missing servos in the same tick; the arm keeps running | `tests/bus-faults.sh` 1 |
| Servo overload (hardware error 0x20, torque off) | FAULT: holds, refuses chunks; on `run` it reboots that servo and switches torque back on | `tests/bus-faults.sh` 2 |
| A whole arm's bus goes silent | FAULT after 5 ticks (100 ms); recovers on `run` once the bus is back | `tests/bus-faults.sh` 3 |

Why emulated over TCP and not a serial port: QEMU's emulated 16550 UART carried about 8 kB/s in our test, and one
arm's bus needs about 11 kB/s at 50 Hz. QEMU's FTDI USB-serial device (the chip in ALOHA's U2D2 adapter) was not
enumerated by QNX's USB stack in our VM. The bytes on the TCP stream are the bytes a U2D2 would carry, and
`dxl_open` opens a serial device instead when given a path.

## On-target tests

`tests/run-on-target.sh` builds and runs on the QNX VM:

- `test_armd`: 38 checks against a second armd instance driven by a fake robot on localhost. They cover start-pose
  wait, latency alignment (action k at tick t0+k), hold when a chunk runs out, refusal of stale, wrong-episode and future
  chunks, producer tracking from the kernel's message info, ensembling weights, per-joint servo speed limits
  (0.063 / 0.096 rad per tick), the takeover ramp, operator stop/run, the status page, zero loop overruns, locked
  memory and zero timer-pulse watchdog timeouts.
- `test_secure`: 22 checks of policyd's containment (`src/lq_secure.h`). It becomes user 1000 like policyd and shows
  that spawning and executable mappings work before `lq_lock_abilities()` and fail after it, that the lock cannot be
  undone, and that everything policyd needs still works (message passing to armd, re-opening its path, threads,
  256 MB of memory, a TCP connect). Then `MsgSend` with a kernel timeout: a server that never replies and one that
  never receives both time out within the test's pass window. It also prints what abilities do not cover: a non-root process
  can still raise its own priority within the non-root range (procnto -P, 63 by default) and signal a process of
  the same user.
- `test_dxl`: 19 checks of the Dynamixel Protocol 2.0 code: the Robotis manual's reference ping packet byte for
  byte, CRC, byte stuffing, CRC errors and garbage on the line, split packets, Sync Write layout, position
  conversion, and a late reply from the same servo not being taken for the current transaction's.
- `ort_golden`: the ONNX policy on QNX vs PyTorch's output on the same input (max difference 2.98e-7).

`tests/bus-faults.sh` runs against the live system and injects servo-bus faults (10 checks, table above).

```
== armd behaviour (fake robot on localhost)
...
38 passed, 0 failed (45 control ticks)
== policyd containment (lq_secure.h: abilities locked, MsgSend timeouts)
...
22 passed, 0 failed
== Dynamixel Protocol 2.0 (src/dxl.c)
19 passed, 0 failed
== ONNX Runtime on QNX vs PyTorch (golden)
actions 1400 values, max |onnx-on-QNX - pytorch| = 2.98e-07 -> PASS
```

## Quick start

Tested on Windows 11 + WSL2 Ubuntu 24.04, with WSL given 8 processors and 8 GB RAM (`.wslconfig`:
`processors=8`, `memory=8GB`); the QEMU guest takes 2 to 4 GB of that.

```bash
# 0. once, by hand: QNX SDP 8.0 + patchset 8.0.6 + mkqnximage in ~/qnx800 (free non-commercial licence,
#    https://qnx.software/en/developers/get-started/qnx-everywhere; steps in docs/SETUP.md)
git clone https://github.com/AbrahamPaulJ/lerobot-qnx && cd lerobot-qnx
scripts/setup.sh                                   # 1. host packages, Python env, export the policy, QNX packages,
                                                   #    build the QEMU image, deploy, run the on-target tests
scripts/up-slm.sh                                  # 2. robot simulator on the host + SLM (armd, 2 x policyd) on QNX
python3 sim/run_episodes.py --episodes 10          # 3. run episodes; success counts from armd's own status page
```

Then try:

| Command | What happens |
|---|---|
| `cat /dev/robot/arm0` (on QNX) or `scripts/qnx-status.sh` | live status: tick, mode, chunk age, producer pid, held ticks, reward |
| `echo stop > /dev/robot/arm0` / `echo run > /dev/robot/arm0` | operator stop: the arm holds, chunks are refused / released |
| `python3 sim/fault_demo.py --seed 1004 --kill-at 120` | `kill -9` the active policy mid-task and watch the standby take over |
| `scripts/demo-run.sh` | record a fault run and render it as video from its per-tick log |
| `tests/run-on-target.sh` | on-target checks: armd (38), policyd containment (22), Dynamixel protocol (19), golden parity |
| `tests/bus-faults.sh` | inject servo-bus faults into the live system (10 checks) |
| `echo "left overload 4" \| nc -u -w1 127.0.0.1 7002` | overload the left elbow servo and watch armd go to FAULT |

`scripts/setup.sh` is idempotent (it skips finished steps). The manual steps behind it are in `docs/SETUP.md`.
On Dec 10 it was run from a fresh clone on a new Ubuntu 24.04 user with nothing installed (QNX SDP copied in as
step 0), followed by steps 2 and 3. That run found five problems that never showed on our own machine (a missing
`python3-venv`, an unpinned torchvision, two missing directories, libvirt's network not started, Windows line
endings in one script that setup.sh did not report as a failure); all are fixed, and a final pass in another new distro ran clean from start to the 10
episodes in 20 minutes (`docs/DESIGN.md`, "Fresh-install test").

## Prototype status and the path to hardware

This is a prototype: no physical robot was in the loop. We had no arm or QNX board during the hackathon (an ALOHA
arm pair costs thousands of dollars and we are in Australia), so everything below the servo bus is simulated.

| Step to a physical ALOHA | Status |
|---|---|
| Control loop, safety (hold, rate clamp, e-stop, FAULT), hot-standby policies | done, tested on QNX |
| Dynamixel Protocol 2.0 driver, ALOHA servo ID map, gripper mapping | done, tested on QNX against the emulated bus |
| Serial transport: `armd -B /dev/serusb1,/dev/serusb2` (two U2D2 adapters, `devc-serusb`, 1 Mbps raw) | code path written, **not tested on hardware** |
| Camera: policyd gets frames over TCP from the simulator | to do: a camera through QNX's camera/sensor framework |
| QNX on a board (Raspberry Pi 5 or x86) instead of QEMU | to do; the policy needs its chunk in under ~0.6 s (30 ticks), so the board's inference time decides whether this model fits or a smaller one is needed |
| Joint limits from the arm's URDF, a hardware e-stop line | to do |

Other limits:
- Inference is CPU-only inside QEMU. The policy stops working above ~30 ticks (0.6 s) of latency even with
  ensembling.
- The QNX packages (ONNX Runtime and its dependencies) come from QNX's 8.0.5/8.0.3 repositories; we install them by
  unpacking the apk files on the host, because the `mkqnximage` image has no `apk`.

## Issues filed upstream
Two things we hit in QNX's ONNX Runtime package, filed with QNX's ports team (status: filed, open):
- [qnx-ports/build-files#361](https://github.com/qnx-ports/build-files/issues/361): the package ships
  `libc++.so.1`, so a C++ program built with SDP 8.0 (`libc++.so.2`) loads two C++ runtimes and crashes on the
  first exception. This is why policyd calls ONNX Runtime through its C API.
- [qnx-ports/build-files#362](https://github.com/qnx-ports/build-files/issues/362): 629 duplicate
  "Schema error ... already registered" messages on every model load.

## Build log

| Date (2026) | Milestone |
|---|---|
| Dec 8 | armd, policyd and the robot simulator in lockstep on QNX 8; the latency finding (76% synchronous, 0 to 4% naive asynchronous); latency-aligned ensembling; SLM restarts and the hot standby |
| Dec 9 | Dynamixel Protocol 2.0 driver and an independent servo emulator; strict scoring from per-tick logs; the second policy (peg insertion); servo speed limits after the first motion limit let the arm snap 0.40 rad in one tick; issues #361 and #362 filed |
| Dec 10 | Rerun with the current armd (38/50 on servo buses, hot standby 14/20); fresh-install test (five setup problems found and fixed); policyd lockdown (22 checks); 200-fault campaign, 0 violations, after the checker found the recovery snap bug |

## Documentation

| Document | What it covers |
|---|---|
| [`docs/DESIGN.md`](docs/DESIGN.md) | Design notes and the method behind every measurement, dated, including what did not work |
| [`docs/SETUP.md`](docs/SETUP.md) | The manual steps behind `scripts/setup.sh` |
| [`docs/codelab/lerobot-policy-on-qnx.md`](docs/codelab/lerobot-policy-on-qnx.md) | Codelab: run a LeRobot policy on QNX 8.0 and keep the arm safe when it is late or dies |
| [`video/README.md`](video/README.md) | How the demo video is made; every figure on its cards is read from `results/` |
| [`results/`](results/) | Raw results; the per-tick logs of the replay-site runs are in `results/episodes/selected/` |

## Licence and credits
Apache-2.0. Uses LeRobot (Apache-2.0), the ACT checkpoint `lerobot/act_aloha_sim_transfer_cube_human`
(Apache-2.0, trained on the MIT-licensed `lerobot/aloha_sim_transfer_cube_human` dataset), gym-aloha and MuJoCo /
dm_control (Apache-2.0), ONNX Runtime (MIT). ACT and temporal ensembling: Zhao et al., "Learning Fine-Grained
Bimanual Manipulation with Low-Cost Hardware", RSS 2023. Built with help from AI coding tools.
