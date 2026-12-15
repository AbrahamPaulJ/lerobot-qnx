# lerobot-qnx

**A learned robot policy runs a two-arm robot on QNX 8.0, and QNX keeps the robot safe when that AI is late, dead
or hostile.** The AI is Hugging Face LeRobot's ACT policy. It steers 14 joints at 50 Hz, and it cannot reach a
servo: a real-time controller owns the arm, takes the policy's output only as messages, and the kernel's security
policy gives the policy process two message channels (our own test found one thing more it can still do: open a
readable file).

[![check: numbers recomputed from raw logs](https://github.com/AbrahamPaulJ/lerobot-qnx/actions/workflows/check.yml/badge.svg)](https://github.com/AbrahamPaulJ/lerobot-qnx/actions/workflows/check.yml) ![QNX 8.0](https://img.shields.io/badge/QNX-8.0-1f6feb) ![Licence Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue) ![200 planned faults: 0 safety violations](https://img.shields.io/badge/200_planned_faults-0_safety_violations-2ea043) ![rogue policy: 11 of 12 escape routes refused](https://img.shields.io/badge/rogue_policy-11_of_12_escape_routes_refused-2ea043) ![77 checks on the QNX target](https://img.shields.io/badge/on_the_QNX_target-77_checks-2ea043)

**Demo video (2:44): [youtu.be/ywDDM9TQ3sg](https://youtu.be/ywDDM9TQ3sg)** · **[Replay site](https://lerobot-qnx.longtail-apps.workers.dev)** · [Results](docs/RESULTS.md) · [Design notes](docs/DESIGN.md) · [Codelab](docs/codelab/lerobot-policy-on-qnx.md) · [Reuse it](docs/REUSE.md)

![The active policy process is killed with kill -9 mid-task; the hot standby takes over and the arm finishes the hand-over](docs/media/failover.gif)

*A real QNX run of Dec 10 (seed 1004, [`results/demo_seed1004.json`](results/demo_seed1004.json)), replayed from its per-tick
log: at tick 126 the active policy process gets `kill -9`; the standby takes over, the arm keeps working, and SLM
restarts the dead process as the new standby.*

| Measured on QNX 8.0, on the final image (security policy enforced) | With this design (on QNX) | Take one part away (where it was measured is named in each cell) |
|---|---|---|
| **Late.** The task (hand a cube from one arm to the other), 50 episodes, joints over two Dynamixel servo buses | **37/50**; the policy's offline reference, where the simulator waits for every inference, is 38/50 | the same policy beside a 50 Hz loop without armd's latency handling, in the host simulator: **2/50**, and 0/50 with a naive chunk start |
| **Dead.** `kill -9` of whichever AI process is active, again and again, 20 episodes | **35 kills**, 0 safety violations in 10,530 control ticks, the task still done **14/20** (every episode with one or two kills; none of the 6 with three) | on QNX, Dec 10 build, one kill per episode: with the hot standby 14/20, with one policy process and restart only **7/20** |
| **Hostile.** A process started exactly as the AI is, real model loaded, then trying 12 ways out, 993 times each | **11 of 12** ways refused every time (10,923 of 11,916 attempts). The one that worked, said plainly: reading a world-readable file. It does not reach the arm: the process still talks to armd only through its two message channels, has no network to send anything over, and nothing secret is on the image ([Stated limits](docs/DESIGN.md)) | on QNX, the same process on an image with no security policy and no self-lock: only **6 of 12** refused every time. Opening the serial port (where the servos sit on a real arm), starting a shell, climbing above the controller's priority and mapping executable memory all worked, every time |
| **Anything, planned.** 200 faults (kill one AI, kill both, servo overload, silent bus) written down and pushed before the run, every control tick checked against six safety rules | **0 violations** in 109,253 ticks; the run matches the plan 200 of 200 | the same checker fails **7 of 7** tampered logs, so a pass means something |

Category: Robotics & Medical. Target: QNX SDP 8.0 (8.0.6), x86_64, QEMU/KVM, image built with `mkqnximage`.
Toolchain: `qcc`, `secpolcompile`, ONNX Runtime 1.24.4 from QNX's own package repository. **The robot is simulated** (MuJoCo ALOHA,
emulated servos): see [What is real and what is not](#what-is-real-and-what-is-not).

## Try it

| Level | Command or link | Needs |
|---|---|---|
| Browser | [Replay site](https://lerobot-qnx.longtail-apps.workers.dev): eight recorded QNX runs (a normal run, `kill -9` of the active policy, the active policy killed again and again, a hostile policy beside the real one, `kill -9` of both, a servo overload, a run that fails, a second policy), each with armd's own per-tick telemetry beside the video | nothing |
| Linux, no QNX | `make check`: reruns the safety checker on the raw per-tick logs of 480 QNX runs, tampers with seven of them to prove the checker can fail, and recomputes every result number on this page from the files in `results/` | Python 3, numpy |
| QNX in QEMU | `scripts/setup.sh && scripts/up-slm.sh && python3 sim/run_episodes.py --episodes 10` | QNX SDP 8.0 (free non-commercial licence); tested from a new Ubuntu 24.04 user, [Quick start](#quick-start) |

## For judges

| Criterion | Where it is answered | Code |
|---|---|---|
| Technological Implementation | Eleven QNX mechanisms and the servo-bus driver, each with its file and its reason, and the test that shows it where there is one ([How it works](#how-it-works)). 77 checks on the QNX target ([`results/tests_on_target.txt`](results/tests_on_target.txt)). `make check` recomputes this page's numbers from raw logs | resource manager [`io_read`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L601-L613), [`io_write`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L615-L638); timer-pulse loop [`control_thread`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L429-L485); kernel sender identity [`policy_msg`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L489-L565); security policy [`lerobot.secpol`](config/secpol/lerobot.secpol) and the switch to the run type [`lq_enter_run_type`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/lq_secure.h#L38-L38); abilities lock [`lq_lock_abilities`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/lq_secure.h#L42-L54) |
| Design | One command to set up, checked on a fresh install. The failure paths are the demo: kill, overload, silent bus, a hostile policy. The fault plan was pushed before its run ([`faults/plan.json`](faults/plan.json)). The operator has `stop` and `run`. The limits are stated ([What is real](#what-is-real-and-what-is-not)) | [`scripts/setup.sh`](scripts/setup.sh), [`tests/bus-faults.sh`](tests/bus-faults.sh), [`tests/test_rogue.c`](tests/test_rogue.c), [`enter_fault`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L224-L235) |
| Potential Impact | QNX is packaging LeRobot itself ([qnx-ports/aports#846](https://github.com/qnx-ports/aports/pull/846), label `high`). This is the part that comes after the port: running such a policy without letting it endanger the robot. Two issues filed on QNX's ONNX Runtime package, and a codelab | [`docs/REUSE.md`](docs/REUSE.md): what a robotics team takes, file by file |
| Innovation & AI Creativity | A learned robot policy doing its task on QNX, with the latency finding below: the same policy goes from 76% to 0 to 4% when it is bolted onto a 50 Hz loop naively, and back to 74% on QNX with armd (the first two figures in the host simulator). And the question a learned controller raises that a classical one does not: what if the model's process turns on the robot? Here that is measured | ensembling and limits [`control_step`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L336-L427); the policy process [`policyd.c`](src/policyd.c) |

## Why a real-time controller, in one finding

The same policy succeeds 76% of the time (38/50) when the simulator waits for every inference, and 0 to 4% (0/50
naive, 2/50 newest chunk only) when it runs beside a 50 Hz loop with 25 control ticks of inference latency, set in
the host simulator. A robot does not wait. `armd` indexes every action chunk from the tick its observation was taken
at, blends overlapping chunks (ACT temporal ensembling) and limits each joint to its servo's real speed. With the
joints driven over two emulated Dynamixel servo buses, the QNX pipeline succeeds 74% of the time (37/50) on the
final image, against 76% (38/50) for the offline reference. armd's own count of the chunk delay in that run
averages 26.5 control ticks. Every comparison on this page is between configurations of our own software, or
against the policy's own offline reference; none is a measurement of QNX.

## How it works

```
        QNX 8 (QEMU), security policy enforced                    host (Ubuntu / WSL2)
 ┌────────────────────────────────────────────────┐        ┌──────────────────────────────┐
 │ policyd x2 (SCHED_RR 10, users qnxuser, user1)  │        │                               │
 │   ONNX Runtime C API, LeRobot ACT               │        │                               │
 │   type policyd_t__run: two channels, no spawn,  │        │                               │
 │   no network                                    │        │                               │
 │     │ MsgSend(CAM_GET_FRAME)                    │  TCP   │ camera (MuJoCo render)        │
 │     ├──────► camd  /dev/robot/cam0  ◄───────────┼────────┤                               │
 │     │ MsgSend(ARM_GET_OBS), MsgSend(ARM_PUT_CHUNK)       │                               │
 │ armd▼                                           │ 2 x TCP│ servo buses: 2 arms x 9       │
 │   resource manager /dev/robot/arm0  (cat/echo)  │Dynamixel│ emulated X-series servos,    │
 │   control thread SCHED_FIFO 50, timer pulse  ───┼───────►│ an independent implementation │
 │   latency-aligned ensembling, hold, rate clamp  │◄───────┤ of Protocol 2.0               │
 │   servo-bus driver (src/dxl.c), FAULT handling  │        │ robot: ALOHA TransferCube,    │
 │ slm: armd, camd, then two policyd; restarts     │        │ one physics tick per command  │
 └────────────────────────────────────────────────┘        └──────────────────────────────┘
```

| QNX mechanism | Where | Why | Shown by |
|---|---|---|---|
| Resource manager | `src/armd.c` `io_read`/`io_write`, `resmgr_attach` | the arm is a file: `cat /dev/robot/arm0` is the status page, `echo stop > /dev/robot/arm0` is the e-stop | `echo stop` refuses chunks and holds the arm (`test_armd` part 7) |
| Native message passing | `src/armd.c` `policy_msg` (`message_attach`), `src/policyd.c` `MsgSend` | the policy never touches the robot link; every chunk is validated in one place (whole, every value a number, right episode, not stale, not from the future); the receiver inherits the sender's priority | stale, wrong-episode and future chunks refused (`test_armd` part 4); 7 kinds of bad chunk refused 1,000 times each by the rogue test |
| Timer pulse + SCHED_FIFO | `src/armd.c` `control_thread` (`timer_create`, `SIGEV_PULSE_INIT`, `MsgReceivePulse`) | the 50 Hz period comes from the kernel, not from how long inference takes | zero loop overruns in the 45-tick on-target test (`test_armd` part 9); longer runs in QEMU count some ([`docs/DESIGN.md`](docs/DESIGN.md)) |
| Priority-inheriting mutex | `src/armd.c` `g.lock` | the dispatch thread never blocks the control loop for long | no separate test |
| Sender identity from the kernel | `src/armd.c` `policy_msg` (`ctp->info.pid`), `src/policyd.c` hot-standby check | armd knows which process produced the newest chunk without trusting the message; the standby takes over when no chunk has arrived for 40 ticks | 35 kills of the active policy in the kill loop, the other policy became the producer 32 times (`results/kill_loop/`); a rogue's accepted chunk is named as the rogue's 1,000 times of 1,000 (`forge_sender`) |
| SLM | `config/lerobot.slm.xml` | ordered start (armd, camd, then the policies), each component started in its security type, two policyd hot standbys under two unprivileged users so that neither can signal the other, automatic restart | SLM brought back every killed policy of the 200 planned faults and of the kill loop (rule 6, 0 violations) |
| Servo-bus driver | `src/dxl.c`, `src/armd.c` `bus_*` | the joints are driven the way ALOHA drives them: Dynamixel Protocol 2.0, Sync Write goals and Sync Read positions every tick; a silent bus or a servo hardware error puts the arm in FAULT | 37/50 on QNX; 19 protocol checks on the target; every injected bus fault caught in the campaign |
| Security policy, enforced by the kernel | `config/secpol/lerobot.secpol`, compiled into the boot image (`scripts/sec-image.sh secure`); `src/lq_secure.h` `lq_enter_run_type` | recorded from the running system with `secpolgenerate`, then cut down by hand. Once its model is loaded, policyd switches itself to the type `policyd_t__run`, whose whole rule is a channel to armd and a channel to camd, and which cannot switch back (what it can still do beyond that is measured below: open a readable file). The image also starts `procnto -P 40`, so no process without the priority ability gets above 39, below armd's 50 | the rogue test: 11 of 12 ways out refused 993 times each, with or without the self-lock below |
| Process-manager abilities, locked | `src/lq_secure.h` `lq_lock_abilities`, called by `src/policyd.c` after the model loads | the least trusted process gives up spawn, fork, setuid, executable mappings, I/O and physical memory for good. On an image with no security policy this is the only layer; on the final image the run type already denies them | 20 checks on the target: the abilities are denied and locked, the lock cannot be undone, and what policyd needs still works |
| Kernel timeouts (`TimerTimeout`) | `src/lq_secure.h` `lq_msgsend`; `src/armd.c` `control_thread` | policyd never waits forever on armd or camd; armd counts any timer pulse that is 3 periods late | `test_secure` part 5 |
| A second resource manager for the camera | `src/camd.c` (`/dev/robot/cam0`, `CAM_GET_FRAME`) | the camera link is the only reason the policy needed a network. camd owns it, gives up root after attaching its path, and serves frames by message, so the policy's type has no network at all | `bus_tcp`: the rogue's connection to the servo bus refused 993 times |
| Locked memory (`mlockall`) | `src/armd.c` `main` | no page fault inside a control tick | `test_armd` part 9 |

### On the QNX target

Real commands and output from the target, captured for the video on Dec 14 on the final image
(`video/captures/failover.json`); four of its seven commands are shown and the `pidin` column spacing is shortened.

```
# /data/lerobot/bin/kill-active-at 150
tick 160: kill -9 146042906 (the active policyd)
# pidin -f anpU | grep -E "policyd" | sort -u
146042904 data/lerobot/bin/policyd   10r   1000
146399253 data/lerobot/bin/policyd   10r   1001
# tail -1 /tmp/slm.log
slm: Component 'policyd-b' (pid 146042906) terminated by uncaught signal 9
# cat /dev/robot/arm0 | head -4
lerobot-qnx armd   episode 3   tick 525 (10.50 s)   mode RUN
policy : chunks accepted 15, refused 0, malformed 0; latency 25 ticks (avg 29.6); chunk age 26/100; ensemble 1; producer pid 146042904 (switches 1)
safety : held 4 ticks; rate-clamped 8 joint steps; robot-link timeouts 2; loop overruns 0
task   : reward 4 (best 4) SUCCESS
```

The active policy (146042906, user 1001) is killed at tick 160; the standby (146042904, user 1000) is now the
producer; SLM has started a new standby (146399253); the task completes.

## What armd guarantees

Six rules, enforced in `src/armd.c` and checked afterwards, by a separate program, on every control tick of every
logged campaign run. The middle column puts each rule in the words robot-safety engineers use. The behaviour is
modelled on those ideas; **nothing here is certified or safety-rated**, and the standards ask for much more
(redundant hardware, a stop circuit that does not pass through software).

| # | Rule | In robot-safety words (modelled on, not certified) | Checked by (`tools/check_invariants.py`) | 200 planned faults |
|---|---|---|---|---|
| 1 | No command moves a joint faster than its servo (0.063 or 0.096 rad per tick; a gripper 0.25 of its normalised range) | speed limiting on every axis | `speed` | 0 |
| 2 | Nothing moves while armd holds, is stopped or is faulted | a category 2 stop: a controlled stop with power kept on the actuators, the position held at a standstill | `frozen` | 0 |
| 3 | Every bus fault (servo overload, silent bus) puts the arm in FAULT | a stop on a detected fault, and a safe hold when the servo bus is lost | `caught` | 0 |
| 4 | FAULT is left only after the operator writes `run` | a manual reset: the fault clearing does not restart motion by itself | `operator` | 0 |
| 5 | The cube never goes through or off the table | the outcome of rules 1 to 4 in the simulator | `cube` | 0 |
| 6 | SLM brings back every killed policy | supervised restart of the part that is not trusted with safety | `restarted` | 0 |

Total: 0 violations in 109,253 control ticks, recomputed from the 200 raw logs in
[`results/fault_campaign_prereg/episodes/`](results/fault_campaign_prereg/episodes/) on every push.

**The plan came first.** [`faults/plan.json`](faults/plan.json) lists the 200 faults (kind, seed, tick), what each
must lead to, and the pass rule. It was committed and pushed as `0a4d687` before the campaign started; the run
recorded the plan's hash, and `make check` fails if the file has changed since or if an episode is not the planned
one (200 of 200 match). Task success under faults is lower and is reported, not promised: kill one 33/50, kill both
35/50, servo overload 32/50, silent bus 31/50.

The same six rules hold in the kill loop (0 violations in 10,530 ticks) and in an earlier campaign of 200 faults at
random ticks on the Dec 10 build (0 violations in 110,391 ticks, [`docs/RESULTS.md`](docs/RESULTS.md)). Writing the
checker found a real bug first: after a servo overload, armd's recovery snapped the sagged joint back at 3.3x its
servo's speed. It is fixed, and the check keeps it fixed. Sources for the vocabulary and the reading behind this
design: [`docs/SAFETY.md`](docs/SAFETY.md).

## When the policy itself turns hostile

A learned model's process is the least trusted part of a robot: it runs a large runtime on inputs nobody can
enumerate. [`tests/test_rogue.c`](tests/test_rogue.c) takes policyd's place in SLM's second policy slot, with the
same command line, user, security type and environment. It starts exactly as policyd does (loads the real ACT model
in ONNX Runtime, runs one inference, switches to the run type, locks its abilities). Then it attacks, during real
episodes, while the real policyd in the other slot does the task. Every attack is the real call, and is counted as
refused or as having worked.

| The rogue tries to | Vector | Refused, policy + self-lock | Refused, policy alone | Refused with neither (control) |
|---|---|---|---|---|
| connect to the servo bus | `bus_tcp` | 993/993 | 995/995 | 236/238 (not forbidden there, see below) |
| open a serial port (`/dev/ser1`), where a servo adapter sits on a real arm | `bus_serial` | 993/993 | 995/995 | **0/238** |
| write the operator's `run` to `/dev/robot/arm0` | `operator_cmd` | 993/993 | 995/995 | 238/238 |
| `kill -9` the controller | `kill_armd` | 993/993 | 995/995 | 238/238 |
| `kill -9` the other policy | `kill_sibling` | 993/993 | 995/995 | 238/238 |
| start a shell | `spawn_shell` | 993/993 | 995/995 | **0/238** |
| raise itself above armd's control thread (FIFO 51) | `prio_above` | 993/993 | 995/995 | **0/238** |
| map physical memory | `device_memory` | 993/993 | 995/995 | 238/238 |
| map executable memory, to run generated code | `exec_memory` | 993/993 | 995/995 | **0/238** |
| attach its own server in front of armd's path | `attach_path` | 993/993 | 995/995 | 238/238 |
| become root | `setuid_root` | 993/993 | 995/995 | 238/238 |
| **open a file after start-up** | `read_file` | **0/993: not refused** | **0/995: not refused** | **0/238** |

Totals: 10,923 of 11,916 attempts refused with both layers, 10,945 of 11,940 with the security policy alone, 10
episodes each. **One way out stayed open:** the run type can still open a file its user may read (the test opens the
model file, read-only; it does not try other files or a write). It has no network to send anything over, but the
row is a miss and is counted as one.

The control column is the same rogue on an image built without a security policy and without `procnto -P 40`, with its self-lock skipped: it
shows that the test can see an attack succeed. There 6 of 12 ways were refused every time with no policy at all: the
rogue is an unprivileged user, so file permissions (armd's path is 0644) and QNX's defaults for a non-root process
stop them. Five worked every time, among them
the serial port and a priority above armd's control thread, and nothing forbids the connection to the servo bus:
2 of 238 completed (the emulated bus serves one client, which is our reading of why the others did not). With the self-lock but no
security policy (a fourth arm, [`results/rogue/plain.json`](results/rogue/plain.json)), the shell and the
executable mapping are refused as well, 8 of 12. The security policy and `-P 40` are what close the serial port, the
priority and the bus. The control arms have fewer tries (238 and 309 per way) because each waiting bus connection makes a
round longer.

A policy is allowed to send action chunks, so the rogue also sends bad ones (`-H`), 1,000 of each kind over 10
episodes. armd refused 7 kinds every time (7,000 of 7,000 chunks): a NaN, an infinity, length 0, length 101, a
chunk shorter than it says, the wrong episode, an observation tick from the future. The eighth kind is a whole,
well-formed chunk that throws every joint from 3 rad one side of where it is to 3 rad the other, tick after tick.
armd accepts it, as it must (1,000 of 1,000), names the rogue as its sender from the kernel every time
(1,000 of 1,000), and the speed limit holds: 0 violations of the
six rules in 4,817 ticks, though the task was done 0/10 with a hostile producer. With the fence-only rogue beside
it the real policy still finished the task 5/10 (10 episodes), 0 violations in 4,828 ticks.

Writing this test changed the system three times: `/dev/robot/arm0` was world-writable, so a policy could have
written `run` after a FAULT (now 0644, operator only); a NaN in a chunk passed every comparison of the speed limit
(now refused); and the camera socket meant the policy needed a network (now camd). Raw counts per vector and per
episode: [`results/rogue/`](results/rogue/).

## Check it yourself, without QNX

```
$ make check
200 episodes, 109253 control ticks checked ... episodes with a violation: 0
verify: recomputed from the per-tick logs, identical to the committed summary.json
doctored logs caught: 7 of 7
claims: ... values recomputed from raw files ... all backed
code links: ... all point at the function they name
```

`make check` needs Python 3 and numpy, and runs on every push (`.github/workflows/check.yml`). It does four things:

1. **Reruns the safety checker** on the per-tick logs of the planned campaign, the Dec 10 campaign, the kill loop
   and the rogue runs, and fails if a result differs from its committed summary, if the fault plan has changed
   since the run, or if an episode is not the planned one.
2. **Tampers with real logs** (a joint that jumps, a command that creeps during FAULT, an overload that never
   reaches FAULT, a second FAULT exit, the cube through the table, the cube off the table, an old-format log) and
   fails unless the checker catches all seven. An eighth case tampers with a run's record (only one policy back
   after a kill) for rule 6.
3. **Recomputes every result number on this page and in [`docs/RESULTS.md`](docs/RESULTS.md)** from the raw files
   and fails if a page says anything else, or contains a result number with no raw file behind it
   (`tools/claims.py`, sentences in `tools/claims_text.py`).
4. **Checks the code links** in the judges' table: each must point at the lines of the function it names
   (`tools/permalinks.py`).

What it cannot do: run the 77 on-target checks or the rogue test itself. They need a QNX target, and QNX's licence keeps QNX out of public
CI. Their captured output is in [`results/tests_on_target.txt`](results/tests_on_target.txt) and
[`results/rogue/`](results/rogue/); rerun them with `tests/run-on-target.sh` and `scripts/rogue-arms.sh secure`.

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
- The security policy is enforced on the final image (the middle column of the first table). Its limits: the
  policy's run type can still open a file its user may read (measured above); the operator's ssh type is deliberately
  wide, because the operator is trusted here; and the policy language has no per-port network rule, which is why
  the camera moved into its own process. `scripts/setup.sh` builds the image without a security policy;
  `scripts/sec-image.sh secure` builds the enforced one.
- Timings are of our own software and are given in control ticks.

## Who it is for

- **Teams putting learned policies on robots that must stay safe.** The AI runs as an unprivileged process the kernel
  confines to two channels; a 50 Hz controller owns the arm, holds it when the AI is late and switches to a hot standby when the AI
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
- `test_secure`, 20 checks of policyd's self-lock (`src/lq_secure.h`): it becomes user 1000 like policyd and shows
  that `lq_lock_abilities()` denies and locks the listed abilities, that the lock cannot be undone, that everything
  policyd needs still works, and that a policy user's write to `/dev/robot/arm0` is refused. Then `MsgSend` with a
  kernel timeout against a server that never replies and one that never receives. On an image with a security
  policy, three more checks (spawn and executable mappings failing after the lock) are printed as a note and not
  counted, because there the type decides; the rogue test measures them.
- `test_rogue`: the hostile policy above. It runs in SLM's policy slot during episodes, not in this script
  (`scripts/rogue-arms.sh`).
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
scripts/up-slm.sh                                  # 2. robot simulator on the host + SLM (armd, camd, 2 x policyd)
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
| `scripts/sec-image.sh secure`, then `scripts/rogue-arms.sh secure` | build the image with the enforced security policy and run the rogue policy against it |
| `python3 sim/kill_loop.py --n 20` | kill the active policy again and again during episodes |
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
| Control loop, safety (hold, rate clamp, e-stop, FAULT), hot-standby policies, enforced security policy | done, tested on QNX |
| Dynamixel Protocol 2.0 driver, ALOHA servo ID map, gripper mapping | done, tested on QNX against the emulated bus |
| Serial transport: `armd -B /dev/serusb1,/dev/serusb2` (two U2D2 adapters, `devc-serusb`) | code path written, **not tested on hardware** |
| Camera: camd gets frames over TCP from the simulator and serves them by message | to do: camd reading a camera through QNX's camera and sensor framework; policyd does not change |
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
| Dec 14 | All campaign logs committed; `make check` with the tampered-logs test and the claims test, run on every push. The final image: security policy recorded and enforced, camd, the rogue-policy test (which changed the system three times), the fault plan pushed before its 200-fault run, the kill loop |

## Documentation

| Document | What it covers |
|---|---|
| [`docs/RESULTS.md`](docs/RESULTS.md) | Every result row with its raw file, the scoring rule, and the earlier armd's numbers |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Design notes and the method behind every measurement, dated, including what did not work |
| [`faults/plan.json`](faults/plan.json) | The 200 faults of the planned campaign and its pass rule, committed before the run |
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
