#!/usr/bin/env python3
"""Keep the per-tick logs of the rogue-policy arms in the campaign layout, so tools/check_invariants.py can
recheck them: results/rogue/logs/<arm>/episodes.jsonl and results/rogue/logs/<arm>/episodes/*.npz.
Run from the repository root after scripts/rogue-arms.sh; arms already kept are rewritten from their json."""
import json, shutil
from pathlib import Path

root = Path.cwd()
for f in sorted((root / "results/rogue").glob("*.json")):
    arm = json.loads(f.read_text())
    d = root / "results/rogue/logs" / f.stem
    (d / "episodes").mkdir(parents=True, exist_ok=True)
    lines, n = [], 0
    for i, r in enumerate(arm["runs"]):
        log = r.get("strict_log")
        if log and (root / log).exists():
            shutil.copy2(root / log, d / "episodes" / Path(log).name); n += 1
        lines.append(json.dumps({"i": i, "seed": r["seed"], "fault": "rogue_" + f.stem, "log": log,
                                 "success_polled": bool(r.get("success")), "final_tick": r.get("tick"),
                                 "held": r.get("held"), "producer_switches": r.get("producer_switches")}))
    (d / "episodes.jsonl").write_text("\n".join(lines) + "\n", newline="\n")
    print(f"{f.stem}: {n} of {len(lines)} logs kept")
