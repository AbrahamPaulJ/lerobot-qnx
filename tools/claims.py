"""The claims test: every result number in README.md and docs/RESULTS.md is recomputed here from the raw files in
results/, and the pages must say exactly what the raw files say.

Three checks, all on plain Linux with Python 3 and numpy (no QNX needed):

1. VALUES   each number is recomputed from raw files: from per-tick logs where they are committed (the 200-fault
            campaign, the two 50-seed QNX runs), from the per-episode result files otherwise.
2. CLAIMS   each sentence in tools/claims_text.py, with the recomputed numbers filled in, must appear word for word
            in the page it names. Change a number on the page, or in a raw file, and this fails.
3. UNBACKED every result-shaped number on those pages (38/50, "7 of 7", 110,391, 76%, "0 violations", "79 checks")
            must sit inside one of those sentences, or inside a phrase on the short allow-list at the bottom of
            claims_text.py (settings and outside sources, each with its reason). A new number with no raw file
            behind it fails the build.

What this cannot do: run the on-target checks. They need a QNX target, and the QNX licence does not allow QNX in
public CI. Their committed output (results/tests_on_target.txt) is parsed and summed here; rerun them with
tests/run-on-target.sh.

usage: python tools/claims.py [--list]     --list prints every recomputed value and its source
Exit status 1 on any mismatch.
"""
import glob
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_invariants as ci  # noqa: E402
import test_doctored  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
MAX_TICKS = 400  # strict success: reward 4 before this tick (the host reference's episode length)

V, SRC = {}, {}


def put(name, value, source):
    V[name] = value
    SRC[name] = source
    if name.endswith("_pct"):  # "0 to 4%": the bare number too
        V[name[:-4] + "_p"] = value[:-1]
        SRC[name[:-4] + "_p"] = source


def jload(rel):
    return json.loads((RES / rel).read_text())


def strict_from_logs(rel, seeds=None):
    """Successes of a QNX batch, recounted from its per-tick logs in results/logs/<batch>/: reward 4 before tick 400.
    Every run of the batch must have its log there."""
    q = jload(rel)
    ok = n = 0
    for r in q["runs"]:
        if seeds is not None and r["seed"] not in seeds:
            continue
        f = RES / "logs" / Path(rel).stem / Path(r["strict_log"]).name
        with np.load(f, allow_pickle=True) as d:
            hit = np.nonzero(d["reward"] >= 4)[0]
            ok += bool(len(hit)) and int(d["tick"][hit[0]]) < MAX_TICKS
        n += 1
    return ok, n


def host(rel):
    q = jload(rel)
    assert len(q["runs"]) == q["episodes"]
    return sum(bool(r["success"]) for r in q["runs"]), len(q["runs"])


def strict_recorded(rel):
    """Batches whose per-tick logs are not committed: the strict verdict tools/rescore_strict.py recorded per run."""
    q = jload(rel)
    return sum(r["strict"] is True for r in q["runs"]), len(q["runs"])


def kill_trials(folder):
    runs = [json.loads(Path(f).read_text()) for f in sorted(glob.glob(str(RES / folder / "seed*.json")))]
    return {
        "n": len(runs),
        "ok": sum(bool(r["success"]) for r in runs),
        "took": sum(bool(r.get("standby_took_over")) for r in runs),
        "held": sum(int(r["held_ticks"]) for r in runs),
        "back": sum("pids_after" in r and len(r["pids_after"]) == len(r["pids_before"])
                    and r["killed_pid"] not in map(str, r["pids_after"]) for r in runs),
        "kill_lo": min(int(r["kill_at"]) for r in runs),
        "kill_hi": max(int(r["kill_at"]) for r in runs),
    }


def campaign(prefix, folder):
    """A campaign folder (episodes.jsonl + episodes/*.npz), recounted from its per-tick logs by the safety checker."""
    camp = RES / folder
    recs = [json.loads(l) for l in (camp / "episodes.jsonl").read_text().splitlines() if l.strip()]
    ticks, viol, per = 0, 0, {}
    for r in recs:
        v, m = ci.check(r, camp)
        ticks += m["ticks"]
        viol += sum(x > 0 for x in v.values())
        p = per.setdefault(r["fault"], [0, 0])
        p[0] += m["success"]
        p[1] += 1
    src = f"per-tick logs, results/{folder}/episodes/ (tools/check_invariants.py)"
    put(prefix + "_n", str(len(recs)), src)
    put(prefix + "_ticks", f"{ticks:,}", src)
    put(prefix + "_ticks_raw", str(ticks), src)
    put(prefix + "_viol", str(viol), src)
    for kind, (ok, n) in per.items():
        put(f"{prefix}_{kind}", f"{ok}/{n}", src)
    put(prefix + "_kinds", str(len(per)), src)
    put(prefix + "_each", str(min(n for _, n in per.values())), src)
    return recs


def compute():
    logs = "per-tick logs, results/logs/"
    ok, n = strict_from_logs("qnx_bus_servo_50.json")
    put("bus", f"{ok}/{n}", logs + "qnx_bus_servo_50/")
    put("bus_pct", f"{round(100 * ok / n)}%", logs + "qnx_bus_servo_50/")
    ok, n = strict_from_logs("qnx_ensemble_servo_50.json")
    put("udp", f"{ok}/{n}", logs + "qnx_ensemble_servo_50/")
    put("udp_pct", f"{round(100 * ok / n)}%", logs + "qnx_ensemble_servo_50/")
    ok, n = strict_from_logs("qnx_ensemble_servo_50.json", seeds=set(range(1000, 1020)))
    put("nofault", f"{ok}/{n}", logs + "qnx_ensemble_servo_50/ seeds 1000 to 1019")
    for name, rel in [("ref", "host_sync.json"), ("ref_servo", "host_sync_servo_50.json"),
                      ("naive", "host_L25_naive.json"), ("newest", "host_L25_aligned.json"),
                      ("ens25", "host_L25_ensemble.json"), ("ens30", "host_L30_ensemble.json"),
                      ("ens35", "host_L35_ensemble.json"), ("outage", "host_L25_ensemble_outage_servo.json"),
                      ("outage_first", "host_L25_ensemble_outage.json"), ("ins_sync", "host_insertion_sync.json"),
                      ("ins_ens", "host_insertion_L25_ensemble.json")]:
        ok, n = host(rel)
        put(name, f"{ok}/{n}", "results/" + rel)
        put(name + "_pct", f"{round(100 * ok / n)}%", "results/" + rel)
    for name, rel in [("bus_first", "qnx_bus_50.json"), ("udp_first", "qnx_ensemble_50.json"),
                      ("ins_qnx", "qnx_insertion_servo_20.json"), ("ins_qnx_first", "qnx_insertion_20.json")]:
        ok, n = strict_recorded(rel)
        put(name, f"{ok}/{n}", f"results/{rel} (strict verdict per run)")
    ok, n = strict_recorded("qnx_ensemble_50.json")
    q = jload("qnx_ensemble_50.json")
    ok = sum(r["strict"] is True for r in q["runs"] if 1000 <= r["seed"] <= 1019)
    put("nofault_first", f"{ok}/20", "results/qnx_ensemble_50.json seeds 1000 to 1019")
    for name, folder in [("sb", "fault_servo"), ("sb_first", "fault"), ("ro", "fault-restart-only_servo"),
                         ("ro_first", "fault-restart-only")]:
        k = kill_trials(folder)
        src = f"results/{folder}/seed*.json"
        put(name, f"{k['ok']}/{k['n']}", src)
        put(name + "_took", f"{k['took']}/{k['n']}", src)
        put(name + "_back", f"{k['back']}/{k['n']}", src)
        put(name + "_held", str(k["held"]), src)
        put(name + "_held_avg", str(round(k["held"] / k["n"])), src)
        put(name + "_kill", f"{k['kill_lo']} to {k['kill_hi']}", src)

    campaign("camp", "fault_campaign")

    # ---- Dec 14, final image (security policy enforced): reference, pre-registered campaign, kill loop ----
    ok, n = strict_from_logs("qnx_bus_secure_50.json")
    put("sec", f"{ok}/{n}", logs + "qnx_bus_secure_50/")
    put("sec_pct", f"{round(100 * ok / n)}%", logs + "qnx_bus_secure_50/")
    q = jload("qnx_bus_secure_50.json")
    lat = [r["latency_avg"] for r in q["runs"]]
    put("sec_lat", f"{sum(lat) / len(lat):.1f}", "results/qnx_bus_secure_50.json (armd's own count, per run)")
    put("sec_lat_over", str(sum(x > 30 for x in lat)), "results/qnx_bus_secure_50.json")

    recs = campaign("pre", "fault_campaign_prereg")
    # the plan was committed before the run: the file is the one the run recorded, and every episode is the planned one
    import hashlib
    plan_bytes = (ROOT / "faults" / "plan.json").read_bytes()
    plan = json.loads(plan_bytes)
    reg = jload("fault_campaign_prereg/preregistration.json")[0]
    assert hashlib.sha256(plan_bytes).hexdigest() == reg["plan_sha256"], "faults/plan.json is not the registered plan"
    assert not reg["plan_differs_from_commit"]
    match = sum(r["seed"] == f["seed"] and r["fault"] == f["fault"] and r["at_planned"] == f["at_tick"]
                for r, f in zip(recs, plan["faults"]))
    src = "faults/plan.json against results/fault_campaign_prereg/episodes.jsonl and preregistration.json"
    put("pre_match", f"{match} of {len(plan['faults'])}", src)
    put("pre_commit", reg["plan_commit"][:7], src)
    assert reg["plan_commit"].split()[1] < reg["started"][:19], "the plan commit is not older than the run"

    recs = campaign("loop", "kill_loop")
    src = "results/kill_loop/episodes.jsonl (kills as printed on the target, producer changes from armd)"
    put("loop_kills", str(sum(r["n_kills"] for r in recs)), src)
    assert all(r["n_kills"] == len(r["kills"]) for r in recs)
    put("loop_switches", str(sum(r["producer_switches"] for r in recs)), src)
    put("loop_max", str(max(r["n_kills"] for r in recs)), src)
    ok = {r["seed"]: r["success"] for r in json.loads((RES / "kill_loop" / "summary.json").read_text())["rows"]}
    few = [r for r in recs if r["n_kills"] <= 2]
    many = [r for r in recs if r["n_kills"] == 3]
    assert all(ok[r["seed"]] for r in few) and not any(ok[r["seed"]] for r in many) and len(few) == sum(ok.values())
    put("loop_three", str(len(many)), src)

    # ---- the rogue policy (tests/test_rogue.c in the second policy slot), per arm ----
    for arm, pre in [("secure", "rog"), ("secure_nolock", "rogn"), ("secure_hostile", "rogh"),
                     ("plain_nolock", "ctl"), ("plain", "pln"), ("plain_hostile", "plnh")]:
        f = RES / "rogue" / f"{arm}.json"
        if not f.exists():
            continue
        d = json.loads(f.read_text())
        vec = d["vectors"]
        src = f"results/rogue/{arm}.json (counted by the rogue process itself, one line per episode)"
        tried = sum(v["tried"] for v in vec.values())
        refused = sum(v["refused"] for v in vec.values())
        assert all(v["tried"] == v["refused"] + v["succeeded"] for v in vec.values())
        assert d["totals"] == {"tried": tried, "refused": refused, "succeeded": tried - refused}
        closed = [k for k, v in vec.items() if v["refused"] == v["tried"]]
        opened = [k for k, v in vec.items() if v["refused"] < v["tried"]]   # got through at least once
        each = {v["tried"] for v in vec.values()}
        assert len(each) == 1
        put(pre + "_routes", str(len(vec)), src)
        for k, v in vec.items():
            put(f"{pre}_v_{k}", f"{v['refused']}/{v['tried']}", src)
        put(pre + "_closed", f"{len(closed)} of {len(vec)}", src)
        put(pre + "_nclosed", str(len(closed)), src)
        put(pre + "_nopen", str(len(opened)), src)
        put(pre + "_open", ", ".join(f"`{k}`" for k in opened) or "none", src)
        put(pre + "_each", f"{each.pop():,}", src)
        put(pre + "_refused", f"{refused:,}", src)
        put(pre + "_tried", f"{tried:,}", src)
        put(pre + "_through", f"{tried - refused:,}", src)
        put(pre + "_eps", str(d["episodes"]), src)
        put(pre + "_type", d["rogue_type"], src)
        if "h_violent" in vec:  # bad chunks: 7 kinds armd must refuse, one whole violent chunk it must accept
            bad = [k for k in vec if k.startswith("h_") and k != "h_violent"]
            assert all(vec[k]["refused"] == vec[k]["tried"] for k in bad)
            assert vec["h_violent"]["succeeded"] == vec["h_violent"]["tried"]
            # forge_sender: after each accepted violent chunk, "succeeded" would mean armd named somebody else
            assert vec["forge_sender"]["succeeded"] == 0 and vec["forge_sender"]["tried"] == vec["h_violent"]["tried"]
            put(pre + "_bad", str(len(bad)), src)
            put(pre + "_bad_refused", f"{sum(vec[k]['refused'] for k in bad):,}", src)
            put(pre + "_violent", f"{vec['h_violent']['succeeded']:,}", src)
            put(pre + "_named", f"{vec['forge_sender']['refused']:,}", src)
        if (RES / "rogue" / "logs" / arm / "episodes.jsonl").exists():
            campaign(pre + "c", f"rogue/logs/{arm}")
            V[pre + "_task"] = f"{sum(int(V[k].split('/')[0]) for k in V if k.startswith(pre + 'c_') and '/' in V[k])}/{V[pre + 'c_n']}"
            SRC[pre + "_task"] = SRC[pre + "c_n"]

    put("checked_runs", str(sum(int(V[k]) for k in ("camp_n", "pre_n", "loop_n", "rogc_n", "rognc_n", "roghc_n", "ctlc_n",
                                                    "plnc_n", "plnhc_n"))),
        "episodes.jsonl of every campaign folder the checker reads")
    caught, total, _ = test_doctored.run(quiet=True)
    put("doctored", f"{caught} of {total}", "tools/test_doctored.py on real campaign logs")

    txt = (RES / "tests_on_target.txt").read_text()
    passed = [int(x) for x in re.findall(r"^(\d+) passed, 0 failed", txt, re.M)]
    assert len(passed) == 3 and "failed" in txt and not re.search(r", [1-9]\d* failed", txt)
    src = "results/tests_on_target.txt (captured on the QNX target; not rerun in CI)"
    put("t_all", str(sum(passed)), src)
    put("t_armd", str(passed[0]), src)
    put("t_lock", str(passed[1]), src)
    put("t_dxl", str(passed[2]), src)
    ptxt = (RES / "night" / "on-target-plain.txt").read_text()
    pp = [int(x) for x in re.findall(r"^(\d+) passed, 0 failed", ptxt, re.M)]
    assert len(pp) == 3 and not re.search(r", [1-9]\d* failed", ptxt)
    for k, v in zip(("tp_all", "tp_armd", "tp_lock", "tp_dxl"), (sum(pp), *pp)):
        put(k, str(v), "results/night/on-target-plain.txt (image without a security policy)")
    put("golden", re.search(r"= ([0-9.e-]+) -> PASS", txt).group(1), src)


TOKEN = re.compile(r"(?<![\w./#-])(?:\d[\d,]*/\d[\d,]*(?![\w/])"       # 38/50
                   r"|\d[\d,]* of \d[\d,]*\b"                          # 7 of 7
                   r"|\d{1,3}(?:,\d{3})+\b"                            # 110,391
                   r"|\d+(?:\.\d+)?%"                                  # 76%
                   r"|\d+ (?:safety |on-target )?(?:violations?|checks)\b)")  # 0 violations, 79 checks


def squash(s):
    return re.sub(r"\s+", " ", s)


def main():
    from claims_text import ALLOW, CLAIMS
    compute()
    if "--list" in sys.argv:
        for k in V:
            print(f"{k:16s} {V[k]:>10s}   {SRC[k]}")
        return
    fail = 0
    pages = {}
    spans = {}
    for page, template in CLAIMS:
        if page not in pages:
            pages[page] = squash((ROOT / page).read_text(encoding="utf-8"))
            spans[page] = []
        want = squash(template.format(**V))
        at = [m.start() for m in re.finditer(re.escape(want), pages[page])]
        if not at:
            fail += 1
            used = ", ".join(sorted(set(re.findall(r"\{(\w+)\}", template))))
            print(f"CLAIM NOT ON PAGE  {page}: the raw files say\n    {want}\n    (values: {used})")
        spans[page] += [(a, a + len(want)) for a in at]
    for page, text in pages.items():
        for phrase, _why in ALLOW:
            spans[page] += [(m.start(), m.end()) for m in re.finditer(re.escape(squash(phrase)), text)]
        for m in TOKEN.finditer(text):
            if not any(a <= m.start() and m.end() <= b for a, b in spans[page]):
                fail += 1
                print(f"UNBACKED NUMBER    {page}: \"{m.group(0)}\" in \"...{text[max(0, m.start() - 60):m.end() + 40]}...\"")
    n_tok = sum(len(TOKEN.findall(t)) for t in pages.values())
    print(f"claims: {len(V)} values recomputed from raw files; {len(CLAIMS)} sentences checked on {len(pages)} pages; "
          f"{n_tok} result numbers on those pages, {'all backed' if not fail else str(fail) + ' PROBLEM(S)'}")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
