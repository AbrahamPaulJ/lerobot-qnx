# The six rules in robot-safety words, and the reading behind the design

**Modelled on, not certified.** armd is a hackathon prototype running in an emulator. It has no safety integrity
level, no redundant channel and no hardware stop circuit. This page borrows the vocabulary of robot and machine
safety so that a reader from that field can see at once what each rule is meant to be, and what is missing.

## The rules

| # | armd's rule | The idea it is modelled on | What a real safety function would add |
|---|---|---|---|
| 1 | No command moves a joint faster than its servo (`control_step`, checked as `speed`) | Speed limiting on every axis | An independent monitor of measured speed, not only a clamp on the command |
| 2 | Nothing moves while armd holds, is stopped or is faulted (`frozen`) | A category 2 stop: "controlled stop by maintaining power to the actuators" [S1], with the position then held, which ISO 10218-1:2011 clause 5.10.2 describes as a "stop condition where position is held at a standstill" [S2] | Standstill monitored by a safety-rated function; a category 0 or 1 stop behind it that removes power |
| 3 | Every bus fault puts the arm in FAULT (`enter_fault`, checked as `caught`) | A stop on a detected fault; a safe hold when the path to the drives is lost | Fault detection with a stated diagnostic coverage; brakes, because a servo with torque off sags (we saw this, rule 1's bug) |
| 4 | FAULT is left only after the operator writes `run` (`io_write`, checked as `operator`) | A manual reset: clearing the fault does not restart motion by itself | A reset device outside the software, at the cell |
| 5 | The cube never goes through or off the table (`cube`) | An outcome check in the simulator, not a safety function | Nothing: it exists to catch the other rules failing |
| 6 | SLM brings back every killed policy (`restarted`) | Supervised restart of the untrusted part | Nothing: availability, not safety |

The split itself is the main idea: the learned policy is treated as a function that may be late, wrong or gone, and
everything that decides whether a joint moves sits in a small, separate, fixed-rate process that the policy can
reach only by sending a message.

## Why inference latency is a control problem

Our own measurement (`docs/RESULTS.md`): the same ACT policy succeeds 38/50 when the simulator waits for each
inference and 0/50 to 2/50 when it runs beside a 50 Hz loop with 25 ticks of latency and no special handling. The
recent literature reports the same class of problem on real robots:

- **ACT** predicts chunks of actions and averages overlapping chunks (temporal ensembling), which is what armd does
  at the tick level [P1].
- **Real-time chunking**: "action chunking ... does not fully address the latency problem, leading to pauses or
  out-of-distribution jerky movements at chunk boundaries" [P2].
- **VLASH**: asynchronous execution has "temporal misalignment ... between the prediction and execution intervals.
  This leads to significant action instability", while synchronous inference "introduces noticeable action stalls"
  [P3].

Those papers change the policy or its sampling. armd takes the other side: it leaves the policy alone and makes the
controller index each chunk from the tick its observation was taken at, so a late chunk is used from the right
place, a chunk from another episode or from the future is refused, and the arm holds when nothing fresh is left.

## Sources, and how each was checked (Dec 14, 2026)

| | Source | Checked |
|---|---|---|
| S1 | IEC 60204-1 stop categories, as paraphrased by Schneider Electric, FAQ FA122781, https://www.se.com/us/en/faqs/FA122781 | The vendor page was opened; the standard itself is paywalled and was not read |
| S2 | ISO 10218-1:2011 clause 5.10.2 (safety-rated monitored stop), as quoted in Universal Robots' compliance table, https://www.universal-robots.com/manuals/EN/HTML/SW10_12/Content/prod-usr-man/complianceUR15/safetyFunctionsAndinterfaces/safety_functions_table2.htm | The vendor page was opened; the standard itself is paywalled and was not read. A 2025 edition of ISO 10218-1 exists; we did not read it and do not cite its wording |
| P1 | T. Z. Zhao, V. Kumar, S. Levine, C. Finn, "Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware", Robotics: Science and Systems 2023, https://arxiv.org/abs/2304.13705 | arXiv and the RSS proceedings page opened |
| P2 | K. Black, M. Y. Galliker, S. Levine, "Real-Time Execution of Action Chunking Flow Policies", 2025, https://arxiv.org/abs/2506.07339 | arXiv abstract opened; quote from the abstract |
| P3 | Tang et al., "VLASH: Real-Time VLAs via Future-State-Aware Asynchronous Inference", 2025, https://arxiv.org/abs/2512.01031 | arXiv abstract opened; quote from the abstract; a preprint |

"Speed limiting", "manual reset" and "safe hold" are used above as plain descriptions. We do not cite a clause for
them because we could not open the standards' own text.
