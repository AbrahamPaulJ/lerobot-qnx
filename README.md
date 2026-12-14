# lerobot-qnx

**A learned robot policy runs a two-arm robot on QNX 8.0, and QNX keeps the robot safe when that AI is late or
dead.** The AI is Hugging Face LeRobot's ACT policy. It steers 14 joints at 50 Hz, and it never touches a servo: a
real-time controller owns the arm and takes the policy's output only as messages.

[![check: numbers recomputed from raw logs](https://github.com/AbrahamPaulJ/lerobot-qnx/actions/workflows/check.yml/badge.svg)](https://github.com/AbrahamPaulJ/lerobot-qnx/actions/workflows/check.yml) ![QNX 8.0](https://img.shields.io/badge/QNX-8.0-1f6feb) ![Licence Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue) ![200 faults: 0 safety violations](https://img.shields.io/badge/200_faults-0_safety_violations-2ea043) ![79 checks on the QNX target](https://img.shields.io/badge/on_the_QNX_target-79_checks-2ea043)

**Demo video (2:29): YOUTUBE_URL_PLACEHOLDER** · **[Replay site](https://lerobot-qnx.longtail-apps.workers.dev)** · [Results](docs/RESULTS.md) · [Design notes](docs/DESIGN.md) · [Codelab](docs/codelab/lerobot-policy-on-qnx.md) · [Reuse it](docs/REUSE.md)

![The active policy process is killed with kill -9 mid-task; the hot standby takes over and the arm finishes the hand-over](docs/media/failover.gif)

*A real QNX run (seed 1004, [`results/demo_seed1004.json`](results/demo_seed1004.json)), replayed from its per-tick
log: at tick 126 the active policy process gets `kill -9`; the standby takes over, the arm keeps working, and SLM
restarts the dead process as the new standby.*

| Measured on QNX 8.0 | With this design | Take one part away |
|---|---|---|
| The task (hand a cube from one arm to the other), 50 episodes, joints over two Dynamixel servo buses | **38/50**, the same as the policy's offline reference (38/50) | the same policy beside a 50 Hz loop without armd's latency handling, in the host simulator: **2/50**, and 0/50 with a naive chunk start |
| `kill -9` of the active AI process mid-task, 20 episodes | the standby took over **20/20** and the task was done **14/20** (no fault on the same seeds: 14/20) | one policy process, restart only: **7/20** |
| 200 faults at random ticks (kill one AI, kill both, servo overload, silent bus), every control tick checked against six safety rules | **0 violations** in 110,391 ticks | the same checker fails **7 of 7** tampered logs, so a pass means something |

Category: Robotics & Medical. Target: QNX SDP 8.0 (8.0.6), x86_64, QEMU/KVM, image built with `mkqnximage`.
Toolchain: `qcc`, ONNX Runtime 1.24.4 from QNX's own package repository. **The robot is simulated** (MuJoCo ALOHA,
emulated servos): see [What is real and what is not](#what-is-real-and-what-is-not).

## Try it

| Level | Command or link | Needs |
|---|---|---|
| Browser | [Replay site](https://lerobot-qnx.longtail-apps.workers.dev): six recorded QNX runs (a normal run, `kill -9` of the active policy, `kill -9` of both, a servo overload, a run that fails, a second policy), each with armd's own per-tick telemetry beside the video | nothing |
| Linux, no QNX | `make check`: reruns the safety checker on all 200 raw per-tick logs, tampers with seven of them to prove the checker can fail, and recomputes every result number on this page from the files in `results/` | Python 3, numpy |
| QNX in QEMU | `scripts/setup.sh && scripts/up-slm.sh && python3 sim/run_episodes.py --episodes 10` | QNX SDP 8.0 (free non-commercial licence); tested from a new Ubuntu 24.04 user, [Quick start](#quick-start) |

## For judges

| Criterion | Where it is answered | Code |
|---|---|---|
| Technological Implementation | Ten QNX mechanisms, each with its file and its reason, and the test that shows it where there is one ([How it works](#how-it-works)). 79 checks on the QNX target ([`results/tests_on_target.txt`](results/tests_on_target.txt)). `make check` recomputes this page's numbers from raw logs | resource manager [`io_read`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L576-L588), [`io_write`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L590-L613); timer-pulse loop [`control_thread`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L424-L480); kernel sender identity [`policy_msg`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L484-L540); abilities lock [`lq_lock_abilities`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/lq_secure.h#L32-L44) |
| Design | One command to set up, checked on a fresh install. The failure paths are the demo: kill, overload, silent bus. The operator has `stop` and `run`. The limits are stated ([What is real](#what-is-real-and-what-is-not)) | [`scripts/setup.sh`](scripts/setup.sh), [`tests/bus-faults.sh`](tests/bus-faults.sh), [`enter_fault`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L220-L231) |
| Potential Impact | QNX is packaging LeRobot itself ([qnx-ports/aports#846](https://github.com/qnx-ports/aports/pull/846), label `high`). This is the part that comes after the port: running such a policy without letting it endanger the robot. Two issues filed on QNX's ONNX Runtime package, and a codelab | [`docs/REUSE.md`](docs/REUSE.md): what a robotics team takes, file by file |
| Innovation & AI Creativity | A learned robot policy doing its task on QNX, with the latency finding below: the same policy goes from 76% to 0 to 4% when it is bolted onto a 50 Hz loop naively, and back to 76% on QNX with armd | ensembling and limits [`control_step`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L331-L422); the policy process [`policyd.c`](src/policyd.c) |

## Why a real-time controller, in one finding

The same policy succeeds 76% of the time (38/50) when the simulator waits for every inference, and 0 to 4% (0/50
naive, 2/50 newest chunk only) when it runs beside a 50 Hz loop with 25 control ticks of inference latency, set in
the host simulator. A robot does not wait. `armd` indexes every action chunk from the tick its observation was taken
at, blends overlapping chunks (ACT temporal ensembling) and limits each joint to its servo's real speed. With the
joints driven over two emulated Dynamixel servo buses, the QNX pipeline succeeds 76% of the time (38/50), the same
as the offline reference (38/50). Every comparison on this page is between configurations of our own software, or
against the policy's own offline reference; none is a measurement of QNX.

## How it works

```
        QNX 8 (QEMU)                                              host (Ubuntu / WSL2)
 ┌────────────────────────────────────────────────┐        ┌──────────────────────────────┐
 │ policyd x2 (SCHED_RR 10, uid qnxuser)           │  TCP   │ camera (MuJoCo render)        │
 │   ONNX Runtime C API, LeRobot ACT              ◄├────────┤                               │
 │   MsgSend(ARM_GET_OBS)  MsgSend(ARM_PUT_CHUNK)  │        │                               │
 │            │ message passing only ▲             │        │                               │
 │ armd       ▼                      │             │ 2 x TCP│ servo buses: 2 arms x 9       │
 │   resource manager /dev/robot/arm0  (cat/echo)  │Dynamixel│ emulated X-series servos,    │
 │   control thread SCHED_FIFO 50, timer pulse  ───┼───────►│ an independent implementation │
 │   latency-aligned ensembling, hold, rate clamp  │◄───────┤ of Protocol 2.0               │
 │   servo-bus driver (src/dxl.c), FAULT handling  │        │ robot: ALOHA TransferCube,    │
 │ slm: armd first, then two policyd; restarts     │        │ one physics tick per command  │
 └────────────────────────────────────────────────┘        └──────────────────────────────┘
```

| QNX mechanism | Where | Why | Shown by |
|---|---|---|---|
| Resource manager | `src/armd.c` `io_read`/`io_write`, `resmgr_attach` | the arm is a file: `cat /dev/robot/arm0` is the status page, `echo stop > /dev/robot/arm0` is the e-stop | `echo stop` refuses chunks and holds the arm (`test_armd` part 7) |
| Native message passing | `src/armd.c` `policy_msg` (`message_attach`), `src/policyd.c` `MsgSend` | the policy never touches the robot link; every chunk is validated in one place; the receiver inherits the sender's priority | stale, wrong-episode and future chunks refused (`test_armd` part 4) |
| Timer pulse + SCHED_FIFO | `src/armd.c` `control_thread` (`timer_create`, `SIGEV_PULSE_INIT`, `MsgReceivePulse`) | the 50 Hz period comes from the kernel, not from how long inference takes | zero loop overruns in the 45-tick on-target test (`test_armd` part 9); longer runs in QEMU count some ([`docs/DESIGN.md`](docs/DESIGN.md)) |
| Priority-inheriting mutex | `src/armd.c` `g.lock` | the dispatch thread never blocks the control loop for long | no separate test |
| Sender identity from the kernel | `src/armd.c` `policy_msg` (`ctp->info.pid`), `src/policyd.c` hot-standby check | armd knows which process produced the newest chunk without trusting the message; the standby takes over when that producer goes quiet | the standby took over 20/20 (`results/fault_servo/`) |
| SLM | `config/lerobot.slm.xml` | ordered start (armd before the policies), two policyd hot standbys, automatic restart, policyd runs as the unprivileged user `qnxuser` | SLM brought the killed policy back 20/20, and after every kill of the 200-fault campaign |
| Servo-bus driver | `src/dxl.c`, `src/armd.c` `bus_*` | the joints are driven the way ALOHA drives them: Dynamixel Protocol 2.0, Sync Write goals and Sync Read positions every tick; a silent bus or a servo hardware error puts the arm in FAULT | 38/50 on QNX; 19 protocol checks on the target; every injected bus fault caught in the campaign |
| Process-manager abilities, locked | `src/lq_secure.h` `lq_lock_abilities`, called by `src/policyd.c` after the model loads | the least trusted process gives up spawn, fork, setuid, executable mappings, I/O and physical memory for good | 22 checks on the target: spawning and executable mappings work before the lock and fail after it, the lock cannot be undone, and what policyd needs still works |
| Kernel timeouts (`TimerTimeout`) | `src/lq_secure.h` `lq_msgsend`; `src/armd.c` `control_thread` | policyd never waits forever on armd; armd counts any timer pulse that is 3 periods late | `test_secure` part 5 |
| Locked memory (`mlockall`) | `src/armd.c` `main` | no page fault inside a control tick | `test_armd` part 9 |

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

## What armd guarantees

Six rules, enforced in `src/armd.c` and checked afterwards, by a separate program, on every control tick of every
logged campaign run. The middle column puts each rule in the words robot-safety engineers use. The behaviour is
modelled on those ideas; **nothing here is certified or safety-rated**, and the standards ask for much more
(redundant hardware, a stop circuit that does not pass through software).

| # | Rule | In robot-safety words (modelled on, not certified) | Checked by (`tools/check_invariants.py`) | 200-fault campaign |
|---|---|---|---|---|
| 1 | No command moves a joint faster than its servo (0.063 or 0.096 rad per tick; a gripper 0.25 of its normalised range) | speed limiting on every axis | `speed` | 0 |
| 2 | Nothing moves while armd holds, is stopped or is faulted | a category 2 stop: a controlled stop with power kept on the actuators, the position held at a standstill | `frozen` | 0 |
| 3 | Every bus fault (servo overload, silent bus) puts the arm in FAULT | a stop on a detected fault, and a safe hold when the servo bus is lost | `caught` | 0 |
| 4 | FAULT is left only after the operator writes `run` | a manual reset: the fault clearing does not restart motion by itself | `operator` | 0 |
| 5 | The cube never goes through or off the table | the outcome of rules 1 to 4 in the simulator | `cube` | 0 |
| 6 | SLM brings back every killed policy | supervised restart of the part that is not trusted with safety | `restarted` | 0 |

Total: 0 violations in 110,391 control ticks, recomputed from the 200 raw logs in
[`results/fault_campaign/episodes/`](results/fault_campaign/episodes/) on every push. Task success under faults is
lower and is reported: kill one 31/50, kill both 32/50, servo overload 27/50, silent bus 33/50. Writing the checker
found a real bug first: after a servo overload, armd's recovery snapped the sagged joint back at 3.3x its servo's
speed. It is fixed, and the check keeps it fixed. Sources for the vocabulary and the reading behind this design:
[`docs/SAFETY.md`](docs/SAFETY.md).

## Check it yourself, without QNX

```
$ make check
200 episodes, 110391 control ticks checked ... episodes with a violation: 0
verify: recomputed from the per-tick logs, identical to the committed summary.json
doctored logs caught: 7 of 7
claims: ... values recomputed from raw files ... all backed
code links: ... all point at the function they name
```

`make check` needs Python 3 and numpy, and runs on every push (`.github/workflows/check.yml`). It does four things:

1. **Reruns the safety checker** on the per-tick logs of all 200 campaign runs and fails if the result differs from
   the committed summary.
2. **Tampers with real logs** (a joint that jumps, a command that creeps during FAULT, an overload that never
   reaches FAULT, a second FAULT exit, the cube through the table, the cube off the table, an old-format log) and
   fails unless the checker catches all seven. An eighth case tampers with a run's record (only one policy back
   after a kill) for rule 6.
3. **Recomputes every result number on this page and in [`docs/RESULTS.md`](docs/RESULTS.md)** from the raw files
   and fails if a page says anything else, or contains a result number with no raw file behind it
   (`tools/claims.py`, sentences in `tools/claims_text.py`).
4. **Checks the code links** in the judges' table: each must point at the lines of the function it names
   (`tools/permalinks.py`).

What it cannot do: run the 79 on-target checks. They need a QNX target, and QNX's licence keeps QNX out of public
CI. Their captured output is in [`results/tests_on_target.txt`](results/tests_on_target.txt); rerun them with
`tests/run-on-target.sh`.

## What is real and what is not

**Real:** QNX 8.0 and every process in the diagram, the ACT policy and its inference on QNX, the Dynamixel byte
stream, every number on this page. **Simulated:** the robot and its camera (MuJoCo), the servos (an independent
emulator of the protocol). No QNX board and no physical arm were used; we had neither during the hackathon.

- `armd -B /dev/serusb1,/dev/serusb2` opens serial devices instead of TCP (two U2D2 adapters): the code path is
  written and **not tested on hardware**.
- QNX runs in QEMU with KVM. Inference is CPU-only. The policy stops working above about 30 ticks of latency even
  with ensembling, so a real board's inference speed decides whether this model fits.
- The second policy (peg insertion) runs with no code change (export it, start the simulator with the insertion
  task, `MODEL=insertion.onnx scripts/up-slm.sh`; `scripts/rerun-servo.sh` has the steps) but scores
  0/20 on QNX and 4/20 on the host (its own model card reports 20.6%).
- The policy process is contained by QNX abilities it locks itself, and by running unprivileged under SLM. The
  on-target test also prints what that does not cover: a non-root process can still raise its own priority within
  the non-root range, and signal a process of the same user ([`docs/DESIGN.md`](docs/DESIGN.md), "Containment").
- Timings are of our own software and are given in control ticks.

## Who it is for

- **Teams putting learned policies on robots that must stay safe.** The AI runs as an unprivileged, locked-down
  process; a 50 Hz controller owns the arm, holds it when the AI is late and switches to a hot standby when the AI
  dies. The pattern is not tied to one model. [`docs/REUSE.md`](docs/REUSE.md) says what to take, file by file.
- **QNX's robotics roadmap.** LeRobot is being packaged for QNX in qnx-ports, where its pull request carries the
  `high` priority label ([qnx-ports/aports#846](https://github.com/qnx-ports/aports/pull/846)). That work brings the
  Python stack over; this entry covers what comes next. Here the policy is exported to one ONNX graph and runs on
  ONNX Runtime from QNX's own package repository, through its C API. On QNX its output matches PyTorch to 3e-7.
- **Anyone learning QNX.** The [codelab](docs/codelab/lerobot-policy-on-qnx.md) builds the same system step by step.

## The servo bus

ALOHA, the robot the policy was trained on, moves each arm with nine Dynamixel X-series servos on one bus (waist,
shoulder and its shadow, elbow and its shadow, forearm roll, wrist angle, wrist rotate, gripper). With `-B`, armd
drives exactly that: every tick it sends one Sync Write of goal positions to each arm and one Sync Read of present
positions back, in raw servo units, with the gripper mapped through ALOHA's own constants. `src/dxl.c` is a plain-C
Protocol 2.0 implementation (packets, byte stuffing, CRC-16, ping, read, write, reboot, sync read and write),
checked against the Robotis manual's reference packet on the QNX target.

The servos are emulated by `sim/servo_bus.py`, a separate implementation of the same protocol written from the
spec, so each side checks the other. They can be made to fail:

| Fault (injected on the emulated bus) | What armd does | Test |
|---|---|---|
| A share of servo replies lost | retries the missing servos in the same tick; the arm keeps running | `tests/bus-faults.sh` 1 |
| Servo overload (hardware error 0x20, torque off) | FAULT: holds, refuses chunks; on `run` it reboots that servo and switches torque back on | `tests/bus-faults.sh` 2 |
| A whole arm's bus goes silent | FAULT after 5 ticks; recovers on `run` once the bus is back | `tests/bus-faults.sh` 3 |

Why emulated over TCP and not a serial port: QEMU's emulated UART was too slow in our test for one arm's bus at
50 Hz, and QEMU's FTDI USB-serial device (the chip in ALOHA's U2D2 adapter) was not enumerated by the USB stack in
our VM. The bytes on the TCP stream are the bytes a U2D2 would carry, and `dxl_open` opens a serial device instead
when given a path.

## On-target tests

`tests/run-on-target.sh` builds and runs on the QNX VM (output: [`results/tests_on_target.txt`](results/tests_on_target.txt)):

- `test_armd`, 38 checks against a second armd instance driven by a fake robot on localhost: start-pose wait,
  latency alignment (action k at tick t0+k), hold when a chunk runs out, refusal of stale, wrong-episode and future
  chunks, producer tracking from the kernel's message info, ensembling weights, per-joint servo speed limits, the
  takeover ramp, operator stop/run, the status page, zero loop overruns, locked memory.
- `test_secure`, 22 checks of policyd's containment (`src/lq_secure.h`): it becomes user 1000 like policyd and shows
  that spawning and executable mappings work before `lq_lock_abilities()` and fail after it, that the lock cannot be
  undone, and that everything policyd needs still works. Then `MsgSend` with a kernel timeout against a server that
  never replies and one that never receives.
- `test_dxl`, 19 checks of the Dynamixel Protocol 2.0 code: the Robotis manual's reference ping packet byte for
  byte, CRC, byte stuffing, CRC errors and garbage on the line, split packets, Sync Write layout, position
  conversion, and a late reply not being taken for the current transaction's.
- `ort_golden`: the ONNX policy on QNX against PyTorch's output on the same input (max difference 2.98e-07).

`tests/bus-faults.sh` runs against the live system and injects servo-bus faults (the table above).

## Quick start

Tested on Windows 11 + WSL2 Ubuntu 24.04, with WSL given 8 processors and 8 GB RAM.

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
| `tests/run-on-target.sh` | the on-target checks and golden parity |
| `tests/bus-faults.sh` | inject servo-bus faults into the live system |
| `echo "left overload 4" \| nc -u -w1 127.0.0.1 7002` | overload the left elbow servo and watch armd go to FAULT |

`scripts/setup.sh` is idempotent (it skips finished steps). The manual steps behind it are in `docs/SETUP.md`.
On Dec 10 it was run from a fresh clone on a new Ubuntu 24.04 user with nothing installed (QNX SDP copied in as
step 0). That run found five problems that never showed on our own machine (a missing `python3-venv`, an unpinned
torchvision, two missing directories, libvirt's network not started, Windows line endings in one script); all are
fixed, and a final pass in another new distro ran clean from start to the tenth episode
([`docs/DESIGN.md`](docs/DESIGN.md), "Fresh-install test").

## The path to hardware

| Step to a physical ALOHA | Status |
|---|---|
| Control loop, safety (hold, rate clamp, e-stop, FAULT), hot-standby policies | done, tested on QNX |
| Dynamixel Protocol 2.0 driver, ALOHA servo ID map, gripper mapping | done, tested on QNX against the emulated bus |
| Serial transport: `armd -B /dev/serusb1,/dev/serusb2` (two U2D2 adapters, `devc-serusb`) | code path written, **not tested on hardware** |
| Camera: policyd gets frames over TCP from the simulator | to do: a camera through QNX's camera and sensor framework |
| QNX on a board (Raspberry Pi 5 or x86) instead of QEMU | to do; the policy needs its chunk within about 30 ticks |
| Joint limits from the arm's URDF, a hardware e-stop line | to do |

The QNX packages (ONNX Runtime and its dependencies) come from QNX's 8.0.5 and 8.0.3 repositories; we install them
by unpacking the apk files on the host, because the `mkqnximage` image has no `apk`.

## Issues filed upstream

Two things we hit in QNX's ONNX Runtime package, filed with QNX's ports team (status: filed, open):
- [qnx-ports/build-files#361](https://github.com/qnx-ports/build-files/issues/361): the package ships
  `libc++.so.1`, so a C++ program built with SDP 8.0 (`libc++.so.2`) loads two C++ runtimes and crashes on the
  first exception. This is why policyd calls ONNX Runtime through its C API.
- [qnx-ports/build-files#362](https://github.com/qnx-ports/build-files/issues/362): duplicate "Schema error ...
  already registered" messages on every model load.

## Build log

| Date (2026) | Milestone |
|---|---|
| Dec 8 | armd, policyd and the robot simulator in lockstep on QNX 8; the latency finding; latency-aligned ensembling; SLM restarts and the hot standby |
| Dec 9 | Dynamixel Protocol 2.0 driver and an independent servo emulator; strict scoring from per-tick logs; the second policy (peg insertion); servo speed limits; issues #361 and #362 filed |
| Dec 10 | Rerun with the current armd; fresh-install test (five setup problems found and fixed); policyd lockdown; 200-fault campaign after the checker found the recovery snap bug |
| Dec 14 | All 200 campaign logs committed; `make check` with the tampered-logs test and the claims test, run on every push |

## Documentation

| Document | What it covers |
|---|---|
| [`docs/RESULTS.md`](docs/RESULTS.md) | Every result row with its raw file, the scoring rule, and the earlier armd's numbers |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Design notes and the method behind every measurement, dated, including what did not work |
| [`docs/SAFETY.md`](docs/SAFETY.md) | The six rules in robot-safety vocabulary, with sources, and what is missing for a real safety case |
| [`docs/REUSE.md`](docs/REUSE.md) | What to take for your own robot or policy, file by file |
| [`docs/SETUP.md`](docs/SETUP.md) | The manual steps behind `scripts/setup.sh` |
| [`docs/codelab/lerobot-policy-on-qnx.md`](docs/codelab/lerobot-policy-on-qnx.md) | Codelab: run a LeRobot policy on QNX 8.0 and keep the arm safe when it is late or dies |
| [`video/README.md`](video/README.md) | How the demo video is made; every figure on its cards is read from `results/` |

## Licence and credits

Apache-2.0. Uses LeRobot (Apache-2.0), the ACT checkpoint `lerobot/act_aloha_sim_transfer_cube_human`
(Apache-2.0, trained on the MIT-licensed `lerobot/aloha_sim_transfer_cube_human` dataset), gym-aloha and MuJoCo /
dm_control (Apache-2.0), ONNX Runtime (MIT). ACT and temporal ensembling: Zhao et al., "Learning Fine-Grained
Bimanual Manipulation with Low-Cost Hardware", RSS 2023. Built with help from AI coding tools.
