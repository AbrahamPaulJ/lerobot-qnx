"""The sentences the claims test enforces (tools/claims.py). Each is (page, sentence); {names} are filled with the
values recomputed from results/ (python tools/claims.py --list shows every value and its raw file). A sentence must
appear on its page word for word, apart from line breaks.

To change a number on a page you change the raw data, not this file.
"""
R, D = "README.md", "docs/RESULTS.md"

CLAIMS = [
    # README: badges and the first table
    (R, "200_faults-{camp_viol}_safety_violations"),
    (R, "![{camp_n} faults: {camp_viol} safety violations]"),
    (R, "on_the_QNX_target-{t_all}_checks"),
    (R, "![{t_all} checks on the QNX target]"),
    (R, "**{bus}**, the same as the policy's offline reference ({ref})"),
    (R, "in the host simulator: **{newest}**, and {naive} with a naive chunk start"),
    (R, "the standby took over **{sb_took}** and the task was done **{sb}** (no fault on the same seeds: {nofault})"),
    (R, "one policy process, restart only: **{ro}**"),
    (R, "| {camp_n} faults at random ticks (kill one AI, kill both, servo overload, silent bus)"),
    (R, "**{camp_viol} violations** in {camp_ticks} ticks"),
    (R, "the same checker fails **{doctored}** tampered logs"),
    # README: body
    (R, "reruns the safety checker on all {camp_n} raw per-tick logs"),
    (R, "{t_all} checks on the QNX target ([`results/tests_on_target.txt`]"),
    (R, "from {ref_pct} to {naive_p} to {newest_pct} when it is bolted onto a 50 Hz loop naively, and back to "
        "{bus_pct} on QNX with armd"),
    (R, "succeeds {ref_pct} of the time ({ref}) when the simulator waits for every inference, and {naive_p} to "
        "{newest_pct} ({naive} naive, {newest} newest chunk only)"),
    (R, "the QNX pipeline succeeds {bus_pct} of the time ({bus}), the same as the offline reference ({ref})"),
    (R, "the standby took over {sb_took} (`results/fault_servo/`)"),
    (R, "SLM brought the killed policy back {sb_back}, and after every kill of the {camp_n}-fault campaign"),
    (R, "{bus} on QNX; {t_dxl} protocol checks on the target"),
    (R, "{t_lock} checks on the target: spawning"),
    (R, "Total: {camp_viol} violations in {camp_ticks} control ticks, recomputed from the {camp_n} raw logs"),
    (R, "kill one {camp_kill_one}, kill both {camp_kill_all}, servo overload {camp_overload}, silent bus "
        "{camp_bus_silence}"),
    (R, "{camp_n} episodes, {camp_ticks_raw} control ticks checked ... episodes with a violation: {camp_viol}"),
    (R, "doctored logs caught: {doctored}"),
    (R, "run the {t_all} on-target checks"),
    (R, "{ins_qnx} on QNX and {ins_sync} on the host"),
    (R, "`test_armd`, {t_armd} checks"),
    (R, "`test_secure`, {t_lock} checks"),
    (R, "`test_dxl`, {t_dxl} checks"),
    (R, "(max difference {golden})"),
    (R, "per-tick logs of all {camp_n} campaign runs"),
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
]

# Result-shaped numbers that are NOT results of ours: settings and outside sources. Each needs its reason.
ALLOW = [
    ("chunk age 28/100", "armd's status page, verbatim terminal capture: age of the chunk over its length"),
    ("reports 20.6%", "LeRobot's own model card for the insertion checkpoint, linked beside it"),
]
