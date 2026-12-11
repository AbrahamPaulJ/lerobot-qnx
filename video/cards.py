"""Draws the cards of video/script.json (kind: card) into work/cards/<id>.png, 1920x1080. Every figure shown or said is
computed here from results/*.json and results/tests_on_target.txt; if a figure in the script disagrees, this stops.

usage: python video/cards.py      (WSL: ~/lerobot-env/bin/python, needs Pillow)
"""
import glob
import json
import pathlib
import re
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
RES = HERE.parent / "results"
OUT = HERE / "work" / "cards"
OUT.mkdir(parents=True, exist_ok=True)
BG, PAPER, MINT, DIM, AMBER, RED, BLUE = (13, 17, 23), (232, 236, 240), (124, 245, 196), (150, 160, 170), \
    (255, 196, 64), (255, 110, 100), (130, 200, 255)
font = lambda size: ImageFont.truetype(str(HERE / "fonts" / "Geist.ttf"), size)  # noqa: E731
mono = lambda size: ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", size)  # noqa: E731


def load(name):
    return json.load(open(RES / name))


# ---- figures, all from the repo's own result files ----
F = {}
F["sync"] = load("host_sync.json")["success"]
F["naive25"] = load("host_L25_naive.json")["success"]
F["aligned25"] = load("host_L25_aligned.json")["success"]
F["qnx"] = load("qnx_bus_servo_50.json").get("strict_success")  # reward 4 within 400 ticks (tools/rescore_strict.py)
F["qnx_lat"] = sum(r["latency_avg"] for r in load("qnx_bus_servo_50.json")["runs"]) / 50
fault = [json.load(open(f)) for f in sorted(glob.glob(str(RES / "fault_servo" / "seed*.json")))]
restart = [json.load(open(f)) for f in sorted(glob.glob(str(RES / "fault-restart-only_servo" / "seed*.json")))]
base = {r["seed"]: r["strict"] for r in load("qnx_ensemble_servo_50.json")["runs"]}  # kill batches run over UDP
F["kills"] = len(fault)
F["takeovers"] = sum(x["standby_took_over"] for x in fault)
F["held_total"] = sum(x["held_ticks"] for x in fault)
F["fault_ok"] = sum(x["success"] for x in fault)
F["nofault_same"] = sum(base[x["seed"]] for x in fault)
F["restart_ok"] = sum(x["success"] for x in restart)
tests = (RES / "tests_on_target.txt").read_text()
camp = load("fault_campaign/summary.json")
F["campaign_n"] = camp["episodes"]
F["campaign_viol"] = sum(camp["violations"].values())
suites = [(int(a), int(b)) for a, b in re.findall(r"(\d+) passed, (\d+) failed", tests)]  # armd, containment, dxl
F["checks"] = sum(a for a, b in suites) if suites and all(b == 0 for a, b in suites) else -1
F["golden"] = float(re.search(r"pytorch\| = ([\d.e+-]+) -> PASS", tests).group(1))
print(F)

expect = {  # what the narration and cards claim
    "sync": 38, "naive25": 0, "aligned25": 2, "qnx": 38, "kills": 20, "takeovers": 20, "held_total": 33,
    "fault_ok": 14, "nofault_same": 14, "restart_ok": 7, "checks": 79, "campaign_n": 200, "campaign_viol": 0}
bad = {k: (F[k], v) for k, v in expect.items() if F[k] != v}
if bad or not (2e-7 < F["golden"] < 4e-7):
    sys.exit(f"figures drifted from the script (actual, claimed): {bad} golden {F['golden']}")


def card(beat, draw_extra=None, caption_band=False):
    im = Image.new("RGB", (1920, 1080), BG)
    d = ImageDraw.Draw(im)
    top = 120 if draw_extra else 400
    d.text((960, top), beat["title"], font=font(104 if len(beat["title"]) < 20 else 88), fill=PAPER, anchor="mm")
    if beat.get("sub"):
        for i, line in enumerate(beat["sub"].split(" | ")):
            d.text((960, top + 140 + i * 64), line, font=font(46), fill=MINT if i == 0 else DIM, anchor="mm")
    if draw_extra:
        draw_extra(d)
    im.save(OUT / f"{beat['id']}.png")
    print("card", beat["id"])


def box(d, xy, title, lines, col):
    d.rounded_rectangle(xy, 18, outline=col, width=4)
    x0, y0 = xy[0] + 28, xy[1] + 22
    d.text((x0, y0), title, font=font(40), fill=col)
    for i, ln in enumerate(lines):
        d.text((x0, y0 + 60 + i * 42), ln, font=mono(27), fill=PAPER)


def arch(d):
    box(d, (90, 230, 760, 560), "policyd  x2 (hot standby)",
        ["ONNX Runtime, LeRobot ACT", "SCHED_RR 10, uid qnxuser", "MsgSend(ARM_GET_OBS)", "MsgSend(ARM_PUT_CHUNK)"], BLUE)
    box(d, (1160, 230, 1830, 560), "armd",
        ["50 Hz timer pulse", "SCHED_FIFO 50", "/dev/robot/arm0", "align + blend chunks", "hold if no chunk"], MINT)
    d.line([(775, 380), (1135, 380)], fill=PAPER, width=5)
    d.polygon([(1135, 366), (1135, 394), (1155, 380)], fill=PAPER)
    d.text((960, 340), "message passing", font=font(32), fill=DIM, anchor="mm")
    d.text((960, 425), "sender pid from", font=font(28), fill=DIM, anchor="mm")
    d.text((960, 460), "the kernel", font=font(28), fill=DIM, anchor="mm")
    d.rounded_rectangle((470, 640, 1450, 780), 18, outline=AMBER, width=4)
    d.text((960, 685), "SLM: starts armd, then both policies; restarts the dead", font=font(34), fill=AMBER, anchor="mm")
    d.text((960, 735), "robot link: UDP, 50 Hz, lockstep with QNX's clock", font=font(30), fill=DIM, anchor="mm")


def latency(d):
    rows = [("Offline: simulator waits for the AI", F["sync"], 50, DIM),
            ("25-tick delay, naive", F["naive25"], 50, RED),
            ("25-tick delay, aligned only", F["aligned25"], 50, RED),
            ("QNX: aligned + blended, servo buses", F["qnx"], 50, MINT)]
    x0, x1, y = 700, 1760, 280
    for label, k, n, col in rows:
        d.text((x0 - 30, y + 30), label, font=font(38), fill=PAPER, anchor="rm")
        w = int((x1 - x0) * k / n)
        d.rectangle([x0, y, x0 + max(w, 6), y + 60], fill=col)
        d.text((x0 + max(w, 6) + 20, y + 30), f"{k}/{n}", font=font(40), fill=col, anchor="lm")
        y += 120
    d.text((960, 790), f"Cube hand-over success, 50 episodes each. Top three: host simulator. QNX: {F['qnx_lat']:.1f} ticks of delay on average",
           font=font(30), fill=DIM, anchor="mm")


for beat in json.loads((HERE / "script.json").read_text(encoding="utf-8"))["beats"]:
    if beat["kind"] != "card":
        continue
    card(beat, {"arch": arch, "latency": latency}.get(beat["id"]))
