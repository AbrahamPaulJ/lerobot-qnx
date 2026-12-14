# Reuse it: what to take, file by file

lerobot-qnx is Apache-2.0. Most of it does not care which robot or which policy you have. This page says which
files you can lift as they are, which you adapt, and which belong to our simulated ALOHA only.

## If you have a different learned policy

| You want | Take | Change |
|---|---|---|
| Your LeRobot policy as one ONNX file with normalisation inside, so the target needs no Python | `tools/export_act.py` | the policy class and the input names; it checks the export against PyTorch before writing |
| A process that runs it on QNX through ONNX Runtime's C API | `src/policyd.c` | `cam_grab` (where images come from) and the tensor shapes |
| The same policy check on the target | `src/ort_golden.c` | nothing: it compares the model's output on QNX with a saved PyTorch output |
| The chunk hand-over | `src/lerobot_qnx.h` | `ARM_DOF`, `ARM_CHUNK_MAX`; the message carries the tick the observation was taken at (`t0`), which is the whole trick |

A second policy (peg insertion) runs here by swapping the model file and the simulator's task, with no code change.

## If you have a different robot

| You want | Take | Change |
|---|---|---|
| A fixed-rate control loop on a kernel timer pulse, with locked memory and a late-pulse counter | `src/armd.c` `control_thread`, `main` | the rate (`ARM_HZ` in `src/lerobot_qnx.h`) |
| Latency-aligned chunk playback, blending of overlapping chunks, hold when nothing fresh is left, a ramp when a policy takes over | `src/armd.c` `control_step`, `policy_msg` | the per-joint speed limits (`SERVO_STEP`) |
| The robot as a file: a status page on `cat`, `stop` / `run` / `reset` on `echo` | `src/armd.c` `io_read`, `io_write`, `format_status` | the words on the page |
| Two policy processes as hot standbys, told apart by the pid the kernel reports for each message | `src/armd.c` `policy_msg` (`ctp->info.pid`), the standby check in `src/policyd.c`, `config/lerobot.slm.xml` | the takeover threshold (60 ticks here) |
| Dynamixel Protocol 2.0 in plain C with no dependencies (packets, CRC-16, byte stuffing, sync read and write, reboot) | `src/dxl.c`, `src/dxl.h` | nothing for X-series servos; `dxl_open` takes a serial device or `tcp:HOST:PORT` |
| A FAULT state that a servo error or a silent bus enters and only the operator leaves | `src/armd.c` `enter_fault`, `bus_recover` | which errors count |

## If you have any untrusted process on QNX

| You want | Take | Change |
|---|---|---|
| A process that gives up spawn, fork, setuid, executable mappings, I/O and physical memory after start-up, for good | `src/lq_secure.h` `lq_lock_abilities` | the list: denying everything also denied `connect()` in our test, so it is a list on purpose |
| `MsgSend` that cannot block forever | `src/lq_secure.h` `lq_msgsend` | the timeout |
| A test that shows the lock working: allowed before, refused after, cannot be undone | `tests/test_secure.c` | the things your process still needs |

## If you want to check a robot's logs, not trust them

| You want | Take | Change |
|---|---|---|
| A checker that reads a per-tick log and applies rules to every tick | `tools/check_invariants.py` | the rules and the log fields (`cmd_target`, `mode`, `full_qpos`) |
| A test that the checker can fail | `tools/test_doctored.py` | one tamper per rule |
| A README whose numbers are recomputed in CI | `tools/claims.py`, `tools/claims_text.py`, `Makefile`, `.github/workflows/check.yml` | the sentences and where each value comes from |
| A fault campaign: one fault per episode at a random tick, checkpointed | `sim/fault_campaign.py` | the fault kinds |

## What is ours only

`sim/robot_server.py`, `sim/aloha_sim.py`, `sim/servo_bus.py` (the MuJoCo ALOHA robot and the servo emulator),
`site/` (the replay site), `video/` (how the demo video is built). `scripts/setup.sh` assumes a `mkqnximage` QEMU
target and a QNX SDP 8.0 install in `~/qnx800`.

## What you still have to do for a real arm

The table in the README ("The path to hardware") is the honest list: the serial transport is written and untested
on hardware, the camera comes from the simulator, there are no joint limits from a URDF and no hardware stop line.
`docs/SAFETY.md` says what a real safety function would add to each rule.
