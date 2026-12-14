"""Build the static replay site (site/) from real episode logs: site/data.json + one replay video per run.

Every event shown on the site comes from the run's own records: the kill tick from the fault record
(results/fault-style JSON), takeovers from the producer pid armd logged every tick, servo faults from the emulated
bus's event log, FAULT and recovery from armd's logged mode. Results rows are read from results/*.json.

usage (WSL): ~/lerobot-env/bin/python tools/build_site.py [--config site/runs.json] [--rerender]
"""
import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODES = ["WAIT", "RUN", "HOLD", "STOP", "FAULT"]


def events_of(d, fault):
    ev = []
    kill_all = bool(fault and not isinstance(fault, list) and fault.get("kill_all"))
    if isinstance(fault, list):  # a kill-loop episode: [{"tick": N, "pid": P}, ...]
        for k in fault:
            ev.append({"tick": int(k["tick"]), "label": f"kill -9 of the active policy process (pid {k['pid']})"})
    elif fault:
        ev.append({"tick": int(fault["kill_at"]), "label": "kill -9 of both policy processes" if kill_all
                   else f"kill -9 of the active policy process (pid {fault['killed_pid']})"})
    if "producer" in d.files and len(d["producer"]):
        prod = d["producer"]
        for i in range(1, len(prod)):
            if prod[i] != prod[i - 1] and prod[i - 1] != 0 and prod[i] != 0:
                who = "restarted policy" if kill_all else "standby policy"
                ev.append({"tick": int(d["tick"][i]), "label": f"{who} (pid {prod[i]}) took over from pid {prod[i - 1]}"})
    mode = d["mode"]
    for i in range(1, len(mode)):
        if mode[i] == 4 and mode[i - 1] != 4:
            ev.append({"tick": int(d["tick"][i]), "label": "armd: FAULT, holding the arm"})
        if mode[i - 1] == 4 and mode[i] != 4:
            ev.append({"tick": int(d["tick"][i]), "label": "operator wrote run: faulted servo rebooted, torque on"})
    if "events" in d.files:
        for e in d["events"]:
            t, text = str(e).split(": ", 1)
            if "rebooted" in text:  # the bus logging armd's reboot, not an injection; armd's mode change covers it
                continue
            ev.append({"tick": int(t), "label": f"injected on the emulated bus: {text}"})
    first = np.argmax(d["reward"] >= 4) if (d["reward"] >= 4).any() else None
    if first is not None:
        ev.append({"tick": int(d["tick"][first]), "label": "task completed (reward 4)"})
    return sorted(ev, key=lambda e: e["tick"])


def results_rows():
    """Every measured result, grouped by the question it answers. Each row: where it ran, a short label, the
    success count and its source file. Labels say what differs from the row above; the group says what is scored."""
    R = ROOT / "results"
    j = lambda n: json.load(open(R / n)) if (R / n).exists() else None  # noqa: E731
    rows = []

    def add(group, where, label, ok, n, src):
        rows.append({"group": group, "where": where, "label": label, "ok": int(ok), "n": int(n), "src": src,
                     "qnx": where == "QNX 8"})

    G1, G2, G3, G4 = "cube", "kill", "insertion", "campaign"
    for f, label in [("host_sync.json", "Reference: the simulator waits for every inference"),
                     ("host_L25_naive.json", "25-tick inference delay, chunks used as they arrive"),
                     ("host_L25_aligned.json", "25-tick delay, chunks aligned to the tick they were computed for")]:
        if j(f): add(G1, "Host", label, j(f)["success"], j(f)["episodes"], f"results/{f}")
    if j("qnx_ensemble_servo_50.json"):
        q = j("qnx_ensemble_servo_50.json")
        add(G1, "QNX 8", "Dec 10 build: armd + policyd, aligned and blended", q.get("strict_success", q["success"]), len(q["runs"]),
            "results/qnx_ensemble_servo_50.json")
    if j("qnx_bus_servo_50.json"):
        q = j("qnx_bus_servo_50.json")
        add(G1, "QNX 8", "Dec 10 build, with the joints driven over emulated Dynamixel servo buses",
            q.get("strict_success", q["success"]), len(q["runs"]), "results/qnx_bus_servo_50.json")
    if j("qnx_bus_secure_50.json"):
        q = j("qnx_bus_secure_50.json")
        add(G1, "QNX 8", "Final image (Dec 14): security policy enforced, servo buses", q["strict_success"],
            len(q["runs"]), "results/qnx_bus_secure_50.json")
    if j("host_L25_ensemble_outage_servo.json"):
        q = j("host_L25_ensemble_outage_servo.json")
        add(G2, "Host", "Same policy outage, no QNX, no restart", q["success"], q["episodes"],
            "results/host_L25_ensemble_outage_servo.json")
    for d, label in [("fault-restart-only_servo", "Dec 10 build: SLM restarts the killed policy (no standby)"),
                     ("fault_servo", "Dec 10 build: hot standby takes over")]:
        fs = sorted(glob.glob(str(R / d / "seed*.json")))
        if fs:
            add(G2, "QNX 8", label, sum(json.load(open(f))["success"] for f in fs), len(fs), f"results/{d}/")
    kl = R / "kill_loop" / "summary.json"
    if kl.exists():
        pf = json.load(open(kl))["per_fault"]["kill_loop"]
        kills = sum(json.loads(l)["n_kills"] for l in open(R / "kill_loop" / "episodes.jsonl") if l.strip())
        add(G2, "QNX 8", f"Final image: the active policy killed again and again ({kills} kills in all)",
            pf["success"], pf["n"], "results/kill_loop/")
    for f, where, label in [("host_insertion_sync.json", "Host", "Reference: the simulator waits for every inference"),
                            ("host_insertion_L25_ensemble.json", "Host", "25-tick delay, aligned and blended"),
                            ("qnx_insertion_servo_20.json", "QNX 8", "Servo buses, servo speed limits")]:
        if j(f):
            q = j(f)
            add(G3, where, label, q.get("strict_success", q["success"]), q.get("episodes", len(q["runs"])), f"results/{f}")
    for arm, label in [("secure", "Final image: security policy and self-lock"),
                       ("secure_nolock", "Final image: security policy alone"),
                       ("plain", "No security policy, self-lock only"),
                       ("plain_nolock", "Control: no security policy, no self-lock")]:
        f = R / "rogue" / f"{arm}.json"
        if f.exists():
            v = json.load(open(f))["vectors"]
            add("rogue", "QNX 8", label, sum(x["refused"] == x["tried"] for x in v.values()), len(v),
                f"results/rogue/{arm}.json")
    camp = R / "fault_campaign_prereg" / "summary.json"
    if camp.exists():
        c = json.load(open(camp))
        for k, label in [("kill_one", "kill -9 of the active policy"), ("kill_all", "kill -9 of both policies"),
                         ("overload", "Servo overload (torque off)"), ("bus_silence", "Servo bus goes silent")]:
            pf = c["per_fault"][k]
            clean = pf["n"] - sum(1 for r in c["rows"] if r.get("fault") == k and any(r["violations"].values())) \
                if c["rows"] and "fault" in c["rows"][0] else pf["n"] - sum(v for kk, v in pf.items() if kk.startswith("viol_"))
            add(G4, "QNX 8", label, clean, pf["n"], "results/fault_campaign_prereg/")
    return rows


def stats():
    """Headline figures, read from the result files so the page cannot drift from them."""
    R = ROOT / "results"
    out = {}
    c = R / "fault_campaign_prereg" / "summary.json"
    if c.exists():
        c = json.load(open(c))
        out["campaign"] = {"episodes": c["episodes"], "ticks": c["ticks"], "violations": sum(c["violations"].values()),
                           "largest_step": round(c["largest_step_ratio"], 3)}
    t = R / "tests_on_target.txt"
    if t.exists():
        import re
        suites = [(int(a), int(b)) for a, b in re.findall(r"(\d+) passed, (\d+) failed", t.read_text())]
        out["tests"] = {"passed": sum(a for a, _ in suites), "failed": sum(b for _, b in suites), "suites": len(suites)}
    if (R / "qnx_bus_secure_50.json").exists():
        q = json.load(open(R / "qnx_bus_secure_50.json"))
        ref = json.load(open(R / "host_sync.json"))
        out["bus"] = {"ok": q["strict_success"], "n": len(q["runs"]), "ref": ref["success"]}
    f = R / "rogue" / "secure.json"
    if f.exists():
        v = json.load(open(f))["vectors"]
        out["rogue"] = {"closed": sum(x["refused"] == x["tried"] for x in v.values()), "n": len(v),
                        "each": max(x["tried"] for x in v.values())}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "site" / "runs.json"))
    ap.add_argument("--rerender", action="store_true")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    out = ROOT / "site"
    (out / "runs").mkdir(parents=True, exist_ok=True)
    runs = []
    for r in cfg["runs"]:
        ep = ROOT / r["episode"]
        d = np.load(ep, allow_pickle=True)
        fault = json.load(open(ROOT / r["fault"])) if r.get("fault") else None
        n = len(d["tick"])
        last = n
        if r.get("until") and (d["reward"] >= 4).any():
            last = min(last, int(np.argmax(d["reward"] >= 4)) + 1 + r["until"])
        if r.get("max_ticks"):
            last = min(last, r["max_ticks"])
        video = out / "runs" / f"{r['id']}.mp4"
        if a.rerender or not video.exists():
            cmd = [sys.executable, str(ROOT / "sim" / "render_episode.py"), str(ep), str(video), "--max-ticks", str(last)]
            if r.get("fault"):
                cmd += ["--kills" if r.get("kills") else "--fault", str(ROOT / r["fault"])]
            env = dict(os.environ, ALOHA_TASK=r.get("gym", "gym_aloha/AlohaTransferCube-v0"))
            subprocess.run(cmd, check=True, env=env, cwd=ROOT / "sim")
        ev = [e for e in events_of(d, fault) if e["tick"] <= int(d["tick"][last - 1])]
        runs.append({
            "id": r["id"], "title": r["title"], "blurb": r["blurb"], "task": r.get("task", "cube hand-over"),
            "seed": int(d["seed"]), "success": bool((d["reward"][:last] >= 4).any()),
            "done_tick": int(d["tick"][int(np.argmax(d["reward"][:last] >= 4))]) if (d["reward"][:last] >= 4).any() else None,
            "video": f"runs/{r['id']}.mp4", "fps": 50,
            "tick": [int(x) for x in d["tick"][:last]], "mode": [MODES[int(x)] for x in d["mode"][:last]],
            "chunk_age": [int(min(x, 999)) for x in d["chunk_age"][:last]], "holds": [int(x) for x in d["holds"][:last]],
            "reward": [int(x) for x in d["reward"][:last]], "events": ev, "source": r["episode"],
            "tag": r.get("tag", ""), "summary": r.get("summary", "")})
        print(f"{r['id']}: {last} ticks, success {runs[-1]['success']}, {len(ev)} events")
    data = {"repo": cfg.get("repo", ""), "youtube": cfg.get("youtube", ""), "runs": runs, "results": results_rows(),
            "stats": stats()}
    (out / "data.json").write_bytes(json.dumps(data, separators=(",", ":")).encode())
    print(f"site/data.json: {len(runs)} runs, {len(data['results'])} result rows")


if __name__ == "__main__":
    main()
