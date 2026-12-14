# Results

Every row names its raw file in `results/`. `make check` recomputes each number on this page from those files
(`tools/claims.py`) and fails if the page says anything else. Rows marked *logs* are recounted from per-tick logs
committed in `results/logs/` or in a campaign's `episodes/` folder; the others from the per-episode result files.

## The final image (Dec 14)

Measured in one block on the image with the security policy enforced (`config/secpol/lerobot.secpol`, policy id in
`results/night/image-secure.txt`), `procnto -P 40`, camd, two policyd under two users, servo buses, VM at 2 GB,
idle PC. The block's rule, written into `scripts/night-block.sh` before it ran: continue only if the 50-seed
reference lands between 32 and 44 of 50.

| Measurement | Result | Source (`results/`) |
|---|---|---|
| Task, 50 seeds, servo buses (*logs*) | **37/50 (74%)**; chunk delay 26.5 ticks on average by armd's count, above 30 in 1 episode (the first after start-up) | `qnx_bus_secure_50.json`, `logs/qnx_bus_secure_50/` |
| Planned campaign: 200 faults (4 kinds x 50), plan pushed as `0a4d687` before the run (*logs*) | **0 violations in 109,253 ticks**; plan matched 200 of 200; task done: kill one 33/50, kill both 35/50, servo overload 32/50, silent bus 31/50 | `fault_campaign_prereg/` (`episodes.jsonl`, `episodes/`, `summary.json`, `preregistration.json`), `../faults/plan.json` |
| Kill loop: `kill -9` of the active policy again and again, 20 seeds (*logs*) | 35 kills (up to 3 in one episode), the producer changed 32 times, **0 violations in 10,530 ticks**, task done 14/20 | `kill_loop/` |
| Rogue policy, security policy + self-lock, 10 episodes (*logs* for the rules) | 11 of 12 vectors refused 993 times each (10,923 of 11,916 attempts); `read_file` not refused; 0 violations in 4,828 ticks; task done 5/10 | `rogue/secure.json`, `rogue/logs/secure/` |
| Rogue policy, security policy alone (no self-lock), 10 episodes (*logs*) | 11 of 12 vectors refused 995 times each (10,945 of 11,940 attempts); `read_file` not refused; 0 violations in 4,737 ticks; task done 5/10 | `rogue/secure_nolock.json`, `rogue/logs/secure_nolock/` |
| Rogue policy sending bad chunks, 10 episodes (*logs*) | 7 bad kinds refused 1,000 times each (7,000 of 7,000 chunks); the violent chunk is accepted 1,000 times and speed-limited, and armd names the rogue as its sender 1,000 times of 1,000; 0 violations in 4,817 ticks; task done 0/10 | `rogue/secure_hostile.json`, `rogue/logs/secure_hostile/` |
| Rogue policy, control: image with no security policy and no `procnto -P 40`, no self-lock, 10 episodes (*logs*) | 6 of 12 vectors refused 238 times each (file permissions and QNX's defaults for a non-root process); `bus_serial`, `spawn_shell`, `prio_above`, `exec_memory`, `read_file` not refused once; `bus_tcp` completed 2 of 238 times (not forbidden there; the emulated bus serves one client); 0 violations in 4,801 ticks; task done 4/10 | `rogue/plain_nolock.json`, `rogue/logs/plain_nolock/` |
| Rogue policy, no security policy, self-lock only, 10 episodes (*logs*) | 8 of 12 vectors refused 309 times each; `bus_serial`, `prio_above`, `read_file` not refused once; `bus_tcp` completed 2 of 309 times; 0 violations in 4,706 ticks; task done 5/10 | `rogue/plain.json`, `rogue/logs/plain/` |
| Rogue policy sending bad chunks, no security policy, 10 episodes (*logs*) | 7 bad kinds refused 1,000 times each, the violent chunk accepted and named as the rogue's, as on the final image (this fence is armd's); 0 violations in 4,918 ticks; task done 0/10 | `rogue/plain_hostile.json`, `rogue/logs/plain_hostile/` |
| On-target tests on the image without a security policy | 80 checks: armd 38, lockdown 23, servo protocol 19 | `night/on-target-plain.txt` |
| On-target tests on this image | 77 checks: armd 38, lockdown 20, servo protocol 19; ONNX on QNX against PyTorch, max difference 2.98e-07 | `tests_on_target.txt` |

In the kill loop and the campaigns an episode runs for about 700 ticks, and success is still "reward 4 before tick
400" only for the 50-seed row; the others count reward 4 within the episode. In the rogue rows the real policy
shares the CPUs with a process that loads the same model and then attacks in a loop.

## The Dec 10 build

Before the security policy, camd and the new standby rule. These rows are the with-and-without comparisons, and they
were not rerun on the final image.

The task is the cube hand-over (ALOHA TransferCube) unless noted. Host rows have no armd. QNX rows were run twice:
with the current armd (each arm joint limited to its Dynamixel servo's real speed, 0.063 or 0.096 rad per tick, and a
25-tick blend whenever a policy takes over), and before that with armd's first motion limit (one 0.25 rad per tick
envelope for every joint). The first limit let the arm snap up to 0.40 rad in one tick, which in the simulator
could throw the cube (`docs/DESIGN.md`, "Motion smoothness").

| Configuration | Success | First armd (0.25 envelope) | Source (`results/`) |
|---|---|---|---|
| Host, synchronous (the simulator waits for each inference): the reference | 38/50 (76%) | | `host_sync.json`; with the current limits 38/50, `host_sync_servo_50.json` |
| Host, asynchronous, 25-tick latency, newest chunk only | 2/50 (4%) | | `host_L25_aligned.json` |
| Host, asynchronous, 25-tick latency, naive chunk start | 0/50 (0%) | | `host_L25_naive.json` |
| Host, asynchronous + ensembling, latency 25 / 30 / 35 ticks | 15/20 / 11/20 / 0/20 | | `host_L25_ensemble.json`, `host_L30_ensemble.json`, `host_L35_ensemble.json` |
| **QNX 8 pipeline (armd + policyd, UDP robot link), 50 seeds** (*logs*) | **34/50 (68%)** | 37/50 | `qnx_ensemble_servo_50.json`, `logs/qnx_ensemble_servo_50/` (first: `qnx_ensemble_50.json`) |
| **QNX 8, joints over two emulated Dynamixel servo buses (`armd -B`), same 50 seeds** (*logs*) | **38/50 (76%)** | 35/50 | `qnx_bus_servo_50.json`, `logs/qnx_bus_servo_50/` (first: `qnx_bus_50.json`) |
| QNX 8, seeds 1000 to 1019 with no fault, from the 50-seed UDP run (*logs*) | 14/20 | 14/20 | seeds 1000 to 1019 of the UDP rows above |
| QNX 8, one policyd, `kill -9` at tick 100 to 119, SLM restart only | 7/20 (arm safely held 139 ticks on average) | 1/20 (189 on average) | `fault-restart-only_servo/` (first: `fault-restart-only/`) |
| Host, the same policy outage, no QNX, same motion limits as armd | 11/20 | 3/20 (no motion limit) | `host_L25_ensemble_outage_servo.json` (first: `host_L25_ensemble_outage.json`) |
| **QNX 8, hot standby, `kill -9` of the active policyd at tick 100 to 121** | **14/20** (standby took over 20/20, SLM brought the killed process back 20/20, 33 held ticks in total) | 11/20 (4 held ticks in total) | `fault_servo/` (first: `fault/`) |
| Second policy, peg insertion: host synchronous / host 25-tick latency + ensembling / QNX 8 with servo buses | 4/20 / 5/20 / 0/20 | QNX 2/20 | `host_insertion_sync.json`, `host_insertion_L25_ensemble.json`, `qnx_insertion_servo_20.json` (first: `qnx_insertion_20.json`) |
| **QNX 8, fault campaign: 200 faults at random ticks (4 kinds x 50), every control tick checked** (*logs*) | **0 violations in 110,391 ticks**; task done: kill one 31/50, kill both 32/50, servo overload 27/50, silent bus 33/50 | (run once, current armd) | `fault_campaign/episodes.jsonl`, `fault_campaign/episodes/`, `fault_campaign/summary.json` |
| The checker on tampered copies of real campaign logs | fails 7 of 7 | | `tools/test_doctored.py` |
| On-target tests | on the final image, above; this build's output is kept in `tests_on_target_2026-12-10.txt` | | |

## How success is scored

Success means the task completed (reward 4) before tick 400, the episode length of the host reference. QNX runs are
scored from the robot simulator's per-tick logs (`tools/rescore_strict.py`), not from the status page polled over
ssh, which stops some ticks late. The four `kill -9` rows and their host control give 900 ticks to every episode,
because a policy restart holds the arm for about 140 ticks; their "no fault" row is at 400 ticks. The campaign gives
each episode about 700 ticks and uses random fault times, so its task counts do not compare with the 400-tick rows.
The kill lands between ticks 100 and 121, not exactly at 100, because the trigger polls the target
(`docs/DESIGN.md`). With 20 episodes per row, differences of a few episodes are within noise.

## What the comparisons are

Every comparison here is between configurations of our own software (with or without armd, ensembling, the hot
standby, the servo limits) or against the policy's own offline reference on the host. None is a measurement of QNX.
Timings are of our own software and are given in control ticks.

The second policy (`lerobot/act_aloha_sim_insertion_human`, peg into socket) shows that the QNX side is not tied to
one model: it runs on the same armd, policyd and SLM configuration by swapping the model file and the simulator's
task, with no code change. Its success rate is
the policy's own: LeRobot reports 20.6% for this checkpoint
([model card](https://huggingface.co/lerobot/act_aloha_sim_insertion_human)).

## Two cautions about the rogue result files

- The `errno` text stored per vector in `rogue/*.json` is not reliable. The test reads `errno` in the same call
  that runs the attempt, and the pattern in the files (each vector showing the error the vector before it would
  give) suggests the compiler read it first. We have not rebuilt and re-run to confirm. The counts (tried, refused,
  succeeded) do not depend on it, and they are all this page and the README use.
- The control image differs from the final one in three things at once: no security policy, no `procnto -P 40`, and
  (in the control arm) no self-lock. The arms do not separate the first two.

## What was removed from the raw files

The host harness also recorded its own clock: a reading at every tick of the per-tick logs, the host time each
episode took, and the model load time policyd prints. Those fields and figures were removed from the files in
`results/` on Dec 14 (`tools/strip_timing.py`), because this record is counts and control ticks. Nothing else was
changed: no rule of the checker and no number on this page reads them, and `make check` gives the same result
before and after. Older commits in the git history still carry those fields; the history was kept as it is because
the plan commit `0a4d687` is the proof that the fault plan came before the run.

## Runs that do not count

`results/invalid-2026-12-11/` holds two 50-episode runs from Dec 11 made while the PC was busy with other work.
Their same-session reference fell far below the idle-PC result, so they measure the busy PC and nothing else. They
are kept so the record is complete, and are quoted nowhere (`docs/DESIGN.md`, "QNX baseline attempt").
