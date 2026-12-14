"""The sentences the claims test enforces (tools/claims.py). Each is (page, sentence); {names} are filled with the
values recomputed from results/ (python tools/claims.py --list shows every value and its raw file). A sentence must
appear on its page word for word, apart from line breaks.

To change a number on a page you change the raw data, not this file.
"""
R, D = "README.md", "docs/RESULTS.md"

CLAIMS = [
    # README: badges and the first table
    (R, "200_planned_faults-{pre_viol}_safety_violations"),
    (R, "![{pre_n} planned faults: {pre_viol} safety violations]"),
    (R, "rogue_policy-{rog_nclosed}_of_{rog_routes}_escape_routes_refused"),
    (R, "![rogue policy: {rog_closed} escape routes refused]"),
    (R, "on_the_QNX_target-{t_all}_checks"),
    (R, "![{t_all} checks on the QNX target]"),
    (R, "**{sec}**; the policy's offline reference, where the simulator waits for every inference, is {ref}"),
    (R, "in the host simulator: **{newest}**, and {naive} with a naive chunk start"),
    (R, "again and again, {loop_n} episodes | **{loop_kills} kills**, {loop_viol} safety violations in {loop_ticks} "
        "control ticks, the task still done **{loop_kill_loop}**"),
    (R, "with the hot standby {sb}, with one policy process and restart only **{ro}**"),
    (R, "trying {rog_routes} ways out, {rog_each} times each | **{rog_closed}** ways refused every time "
        "({rog_refused} of {rog_tried} attempts)"),
    (R, "no security policy and no self-lock: only **{ctl_closed}** refused every time"),
    (R, "| **Anything, planned.** {pre_n} faults (kill one AI, kill both, servo overload, silent bus)"),
    (R, "**{pre_viol} violations** in {pre_ticks} ticks; the run matches the plan {pre_match}"),
    (R, "the same checker fails **{doctored}** tampered logs"),
    # README: body
    (R, "raw per-tick logs of {checked_runs} QNX runs"),
    (R, "{t_all} checks on the QNX target ([`results/tests_on_target.txt`]"),
    (R, "from {ref_pct} to {naive_p} to {newest_pct} when it is bolted onto a 50 Hz loop naively, and back to "
        "{sec_pct} on QNX with armd"),
    (R, "succeeds {ref_pct} of the time ({ref}) when the simulator waits for every inference, and {naive_p} to "
        "{newest_pct} ({naive} naive, {newest} newest chunk only)"),
    (R, "the QNX pipeline succeeds {sec_pct} of the time ({sec}) on the final image, against {ref_pct} ({ref}) for "
        "the offline reference. armd's own count of the chunk delay in that run averages {sec_lat} control ticks"),
    (R, "{rogh_bad} kinds of bad chunk refused {rogh_each} times each by the rogue test"),
    (R, "{loop_kills} kills of the active policy in the kill loop, the other policy became the producer "
        "{loop_switches} times"),
    (R, "named as the rogue's {rogh_named} times of {rogh_violent} (`forge_sender`)"),
    (R, "every killed policy of the {pre_n} planned faults and of the kill loop (rule 6, {pre_viol} violations)"),
    (R, "{sec} on QNX; {t_dxl} protocol checks on the target"),
    (R, "the rogue test: {rog_closed} ways out refused {rog_each} times each"),
    (R, "{t_lock} checks on the target: the abilities"),
    (R, "`bus_tcp`: the rogue's connection to the servo bus refused {rog_each} times"),
    (R, "Total: {pre_viol} violations in {pre_ticks} control ticks, recomputed from the {pre_n} raw logs"),
    (R, "pushed as `{pre_commit}` before the campaign started"),
    (R, "({pre_match} match)"),
    (R, "kill one {pre_kill_one}, kill both {pre_kill_all}, servo overload {pre_overload}, silent bus "
        "{pre_bus_silence}"),
    (R, "in the kill loop ({loop_viol} violations in {loop_ticks} ticks) and in an earlier campaign of {camp_n} "
        "faults at random ticks on the Dec 10 build ({camp_viol} violations in {camp_ticks} ticks"),
    (R, "Totals: {rog_refused} of {rog_tried} attempts refused with both layers, {rogn_refused} of {rogn_tried} "
        "with the security policy alone, {rog_eps} episodes each"),
    (R, "{rogh_each} of each kind over {rogh_eps} episodes. armd refused {rogh_bad} kinds every time "
        "({rogh_bad_refused} of {rogh_bad_refused} chunks)"),
    (R, "as it must ({rogh_violent} of {rogh_violent}), names the rogue as its sender from the kernel every time"),
    (R, "({rogh_named} of {rogh_violent}), and the speed limit holds"),
    (R, "(every episode with one or two kills; none of the {loop_three} with three)"),
    (R, "{roghc_viol} violations of the six rules in {roghc_ticks} ticks, though the task was done {rogh_task} "
        "with a hostile producer"),
    (R, "finished the task {rog_task} ({rog_eps} episodes), {rogc_viol} violations in "
        "{rogc_ticks} ticks"),
    (R, "{pre_n} episodes, {pre_ticks_raw} control ticks checked ... episodes with a violation: {pre_viol}"),
    (R, "doctored logs caught: {doctored}"),
    (R, "run the {t_all} on-target checks"),
    (R, "{ins_qnx} on QNX and {ins_sync} on the host"),
    (R, "`test_armd`, {t_armd} checks"),
    (R, "`test_secure`, {t_lock} checks"),
    (R, "`test_dxl`, {t_dxl} checks"),
    (R, "(max difference {golden})"),
]
ROGUE_ROWS = ["bus_tcp", "bus_serial", "operator_cmd", "kill_armd", "kill_sibling", "spawn_shell", "prio_above",
              "device_memory", "exec_memory", "attach_path", "setuid_root"]
CLAIMS += [(R, "| `%s` | {rog_v_%s} | {rogn_v_%s} |" % (v, v, v)) for v in ROGUE_ROWS]
CLAIMS += [(R, "{ctl_v_%s}" % v) for v in ROGUE_ROWS]
CLAIMS += [
    (R, "| `read_file` | **{rog_v_read_file}: not refused** | **{rogn_v_read_file}: not refused** | "
        "**{ctl_v_read_file}** |"),
    (R, "There {ctl_closed} ways were refused every time"),
    (R, "2 of {ctl_each} completed"),
    (R, "are refused as well, {pln_closed}"),
    (R, "({ctl_each} and {pln_each} per way)"),
    (D, "{ctl_closed} vectors refused {ctl_each} times each (file permissions and QNX's defaults for a non-root process)"),
    (D, "`bus_tcp` completed 2 of {ctl_each} times (not forbidden there; the emulated bus serves one client); "
        "{ctlc_viol} violations in {ctlc_ticks} ticks; task done {ctl_task}"),
    (D, "{pln_closed} vectors refused {pln_each} times each; `bus_serial`, `prio_above`, `read_file` not refused "
        "once; `bus_tcp` completed 2 of {pln_each} times; {plnc_viol} violations in {plnc_ticks} ticks; task done "
        "{pln_task}"),
    (D, "{plnh_bad} bad kinds refused {plnh_each} times each, the violent chunk accepted and named as the rogue's, as on the final image (this fence is armd's); "
        "{plnhc_viol} violations in {plnhc_ticks} ticks; task done {plnh_task}"),
    (D, "{tp_all} checks: armd {tp_armd}, lockdown {tp_lock}, servo protocol {tp_dxl} |"),
    # docs/RESULTS.md
    (D, "the reference | {ref} ({ref_pct}) | | `host_sync.json`; with the current limits {ref_servo}, "
        "`host_sync_servo_50.json`"),
    (D, "newest chunk only | {newest} ({newest_pct}) |"),
    (D, "naive chunk start | {naive} ({naive_pct}) |"),
    (D, "latency 25 / 30 / 35 ticks | {ens25} / {ens30} / {ens35} |"),
    (D, "| **{udp} ({udp_pct})** | {udp_first} |"),
    (D, "| **{bus} ({bus_pct})** | {bus_first} |"),
    (D, "from the 50-seed UDP run (*logs*) | {nofault} | {nofault_first} |"),
    (D, "`kill -9` at tick {ro_kill}, SLM restart only | {ro} (arm safely held {ro_held_avg} ticks on average) | "
        "{ro_first} ({ro_first_held_avg} on average) |"),
    (D, "same motion limits as armd | {outage} | {outage_first} (no motion limit) |"),
    (D, "`kill -9` of the active policyd at tick {sb_kill}** | **{sb}** (standby took over {sb_took}, SLM brought "
        "the killed process back {sb_back}, {sb_held} held ticks in total) | {sb_first} ({sb_first_held} held ticks "
        "in total) |"),
    (D, "QNX 8 with servo buses | {ins_sync} / {ins_ens} / {ins_qnx} | QNX {ins_qnx_first} |"),
    (D, "fault campaign: {camp_n} faults at random ticks ({camp_kinds} kinds x {camp_each})"),
    (D, "**{camp_viol} violations in {camp_ticks} ticks**; task done: kill one {camp_kill_one}, kill both "
        "{camp_kill_all}, servo overload {camp_overload}, silent bus {camp_bus_silence}"),
    (D, "fails {doctored} |"),
    (D, "{t_all} checks: armd {t_armd}, lockdown {t_lock}, servo protocol {t_dxl}; ONNX on QNX against PyTorch, max "
        "difference {golden}"),
    (D, "**{sec} ({sec_pct})**; chunk delay {sec_lat} ticks on average by armd's count, above 30 in {sec_lat_over} "
        "episode"),
    (D, "{pre_n} faults ({pre_kinds} kinds x {pre_each}), plan pushed as `{pre_commit}` before the run"),
    (D, "**{pre_viol} violations in {pre_ticks} ticks**; plan matched {pre_match}; task done: kill one "
        "{pre_kill_one}, kill both {pre_kill_all}, servo overload {pre_overload}, silent bus {pre_bus_silence}"),
    (D, "{loop_n} seeds (*logs*) | {loop_kills} kills (up to {loop_max} in one episode), the producer changed "
        "{loop_switches} times, **{loop_viol} violations in {loop_ticks} ticks**, task done {loop_kill_loop}"),
    (D, "{rog_eps} episodes (*logs* for the rules) | {rog_closed} vectors refused {rog_each} times each "
        "({rog_refused} of {rog_tried} attempts); {rog_open} not refused; {rogc_viol} violations in {rogc_ticks} "
        "ticks; task done {rog_task}"),
    (D, "{rogn_closed} vectors refused {rogn_each} times each ({rogn_refused} of {rogn_tried} attempts); "
        "{rogn_open} not refused; {rognc_viol} violations in {rognc_ticks} ticks; task done {rogn_task}"),
    (D, "{rogh_bad} bad kinds refused {rogh_each} times each ({rogh_bad_refused} of {rogh_bad_refused} chunks); the violent "
        "chunk is accepted {rogh_violent} times and speed-limited, and armd names the rogue as its sender {rogh_named} times "
        "of {rogh_violent}; {roghc_viol} violations in {roghc_ticks} ticks; task done {rogh_task}"),
]

# Result-shaped numbers that are NOT results of ours: settings and outside sources. Each needs its reason.
ALLOW = [
    ("chunk age 26/100", "armd's status page, verbatim terminal capture: age of the chunk over its length"),
    ("between 32 and 44 of 50", "the validity band of the reference run, a rule written into scripts/night-block.sh"),
    ("reports 20.6%", "LeRobot's own model card for the insertion checkpoint, linked beside it"),
]
