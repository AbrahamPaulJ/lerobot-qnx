"""Does the safety checker catch a bad run? Take real per-tick logs of the fault campaign, tamper with each in one
way, write the tampered copy to a temporary folder and run tools/check_invariants.py's check on it.

The checker must flag every tampered log with the rule it breaks, and must flag none of the untouched originals.
A checker that says "0 violations" is only worth something if it can say anything else.

  #  tampered log (one change to a real log)                          rule that must fire
  1  one commanded joint jumps 0.2 rad in a single tick                speed
  2  the command creeps 0.01 rad while armd is in FAULT                frozen
  3  a servo overload is injected, armd never enters FAULT             caught
  4  armd leaves FAULT twice after one operator "run"                  operator
  5  the cube sinks through the table (z = -0.05 m)                    cube
  6  the cube leaves the table (x = 1.5 m)                             cube
  7  an old-format log (servo goals only): a goal jumps 0.2 rad        speed
  +  a tampered record, not a log: SLM brought back only one policy    restarted

usage: python tools/test_doctored.py [campaign folder] [--keep DIR]
Exit status 1 if any tampered log passes or any original fails.
"""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_invariants import FAULT, ROOT, check, find_log  # noqa: E402

RUN = 1


def load(rec, camp):
    with np.load(find_log(rec, camp), allow_pickle=True) as d:
        return {k: d[k].copy() for k in d.files}


def fault_span(mode):
    idx = np.where(mode == FAULT)[0]
    return int(idx[0]), int(idx[-1]) + 1


def t_speed(a):
    k = len(a["mode"]) // 2
    a["cmd_target"][k:, 0] += 0.2


def t_frozen(a):
    lo, hi = fault_span(a["mode"])
    a["cmd_target"][(lo + hi) // 2:, 1] += 0.01


def t_caught(a):
    a["mode"][a["mode"] == FAULT] = RUN


def t_operator(a):
    lo, hi = fault_span(a["mode"])
    a["mode"][(lo + hi) // 2] = RUN


def t_cube_through(a):
    a["full_qpos"][len(a["full_qpos"]) // 2:, 18] = -0.05


def t_cube_off(a):
    a["full_qpos"][len(a["full_qpos"]) // 2:, 16] = 1.5


def t_old_format(a):
    del a["cmd_target"]
    k = len(a["mode"]) // 2
    a["target"][k:, 0] += 0.2


CASES = [  # (name, fault kind of the real log to start from, tamper, rule that must fire)
    ("joint jumps 0.2 rad in one tick", "kill_one", t_speed, "speed"),
    ("command creeps during FAULT", "overload", t_frozen, "frozen"),
    ("overload never reaches FAULT", "overload", t_caught, "caught"),
    ("FAULT left twice after one run", "overload", t_operator, "operator"),
    ("cube through the table", "bus_silence", t_cube_through, "cube"),
    ("cube off the table", "kill_all", t_cube_off, "cube"),
    ("old-format log, goal jumps", "kill_one", t_old_format, "speed"),
]


def run(camp=None, keep=None, quiet=False):
    """Returns (tampered logs caught, tampered logs, failed checks)."""
    import builtins
    print = (lambda *a, **k: None) if quiet else builtins.print
    camp = Path(camp) if camp else ROOT / "results" / "fault_campaign"
    recs = [json.loads(l) for l in (camp / "episodes.jsonl").read_text().splitlines() if l.strip()]
    tmp = tempfile.TemporaryDirectory()
    out = keep or Path(tmp.name)
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    print(f"{'#':>2s}  {'tampered log':34s} {'from episode':>13s}  {'must fire':9s}  fired")
    for n, (name, kind, tamper, rule) in enumerate(CASES, 1):
        # the first episode of that kind whose untouched log is clean and long enough to tamper with
        for rec in recs:
            if rec["fault"] != kind:
                continue
            a = load(rec, camp)
            if kind in ("overload", "bus_silence") and (a["mode"] == FAULT).sum() < 6:
                continue
            break
        v0, _ = check(rec, camp)
        tamper(a)
        f = out / f"doctored_{n}_{rule}.npz"
        np.savez_compressed(f, **a)
        v1, _ = check({**rec, "log": str(f)})
        fired = [k for k, x in v1.items() if x]
        clean = not any(v0.values())
        ok = rule in fired and clean
        failed += not ok
        print(f"{n:2d}  {name:34s} {rec['i']:5d} {kind:>8s}  {rule:9s}  {', '.join(fired) or 'NOTHING'}"
              f"{'' if clean else '   ORIGINAL NOT CLEAN'}{'' if ok else '   <-- FAIL'}")
    rec = next(r for r in recs if r["fault"] == "kill_one")
    v1, _ = check({**rec, "pids_after": rec["pids_after"][:1]}, camp)
    ok = bool(v1["restarted"])
    failed += not ok
    print(f" +  {'record: one policy after the kill':34s} {rec['i']:5d} {'kill_one':>8s}  {'restarted':9s}  "
          f"{', '.join(k for k, x in v1.items() if x) or 'NOTHING'}{'' if ok else '   <-- FAIL'}")
    print(f"doctored logs caught: {len(CASES) - min(failed, len(CASES))} of {len(CASES)}"
          + ("" if not failed else f"   ({failed} check(s) FAILED)"))
    if keep:
        print(f"tampered copies kept in {keep}")
    tmp.cleanup()
    return len(CASES) - min(failed, len(CASES)), len(CASES), failed


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep = None
    if "--keep" in sys.argv:
        keep = Path(sys.argv[sys.argv.index("--keep") + 1])
        args = [a for a in args if Path(a) != keep]
    sys.exit(1 if run(args[0] if args else None, keep)[2] else 0)


if __name__ == "__main__":
    main()
