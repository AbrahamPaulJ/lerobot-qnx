"""Remove host wall-clock fields from the committed result files. The published record is counts and control ticks.

What it removes, and nothing else:
- per-tick logs (*.npz): the array "wall" (the host simulator's clock reading at each tick)
- per-episode records (*.json, *.jsonl): the keys "wall", "wall_s", "operator_run_wall"
- text logs (*.log, *.txt): the figure in "loaded in N ms" lines and in "(expected N min)" and "N s" episode lines

No rule of tools/check_invariants.py and no number of tools/claims.py reads any of these. Run it after new results
are added; notes/preflight.sh fails if a timing field is left. usage: python tools/strip_timing.py [--check] [--tracked]
"""
import json
import re
import sys
from pathlib import Path

import numpy as np

RES = Path(__file__).resolve().parents[1] / "results"
KEYS = {"wall", "wall_s", "operator_run_wall"}
TEXT = [(re.compile(r"loaded in \d+ ms"), "loaded"), (re.compile(r" \(expected \d+ min\)"), ""),
        (re.compile(r"(\) )\d+(?:\.\d+)? s$", re.M), r"\1"), (re.compile(r"last inference \d+ ms; "), "")]


def scrub(o):
    if isinstance(o, dict):
        return {k: scrub(v) for k, v in o.items() if k not in KEYS}
    if isinstance(o, list):
        return [scrub(x) for x in o]
    return o


def main():
    check = "--check" in sys.argv
    left = 0
    files = sorted(RES.rglob("*"))
    if "--tracked" in sys.argv:  # only what git would publish (a working tree may hold ignored local logs)
        import subprocess
        out = subprocess.run(["git", "ls-files", "results"], cwd=RES.parent, capture_output=True, text=True).stdout
        files = [RES.parent / x for x in out.splitlines()]
    for f in files:
        if f.suffix == ".npz":
            with np.load(f, allow_pickle=True) as d:
                if "wall" not in d.files:
                    continue
                keep = {k: d[k] for k in d.files if k != "wall"}
            left += 1
            if not check:
                np.savez_compressed(f, **keep)
        elif f.suffix in (".json", ".jsonl"):
            raw = f.read_text(encoding="utf-8")
            if not any(f'"{k}"' in raw for k in KEYS):
                continue
            left += 1
            if check:
                continue
            if f.suffix == ".jsonl":
                out = "".join(json.dumps(scrub(json.loads(l))) + "\n" for l in raw.splitlines() if l.strip())
            else:
                out = json.dumps(scrub(json.loads(raw)), indent=1 if "\n" in raw.strip() else None) + "\n"
            f.write_text(out, encoding="utf-8", newline="\n")
        elif f.suffix in (".log", ".txt"):
            raw = f.read_text(encoding="utf-8", errors="replace")
            out = raw
            for rx, to in TEXT:
                out = rx.sub(to, out)
            if out != raw:
                left += 1
                if not check:
                    f.write_text(out, encoding="utf-8", newline="\n")
    print(f"timing fields: {left} file(s) {'still carry one' if check else 'cleaned'}")
    sys.exit(1 if check and left else 0)


if __name__ == "__main__":
    main()
