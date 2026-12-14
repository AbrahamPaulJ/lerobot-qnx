"""Draws the cards of video/script.json (kind: card) into work/cards/<id>.png, 1920x1080. Every figure shown or said is
recomputed from the raw files in results/ by tools/claims.py (the same code CI runs); if the script was written for a
different value, this stops.

usage: python video/cards.py      (needs Pillow and numpy; WSL ~/lerobot-env/bin/python or Windows python)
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
MONO = next(f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "C:/Windows/Fonts/consola.ttf")
            if pathlib.Path(f).exists())
mono = lambda size: ImageFont.truetype(MONO, size)  # noqa: E731


# ---- figures: the same values the claims test recomputes from results/ (tools/claims.py) ----
sys.path.insert(0, str(HERE.parent / "tools"))
import claims  # noqa: E402

claims.compute()
F = dict(claims.V)
SCRIPT = json.loads((HERE / "script.json").read_text(encoding="utf-8"))
# Each beat lists the values its words were written for ("uses": {"bus": "38/50"}): the spoken line cannot be
# templated, so if a raw file changes, this stops before a card or a line goes out with an old number.
bad = {f"{b['id']}.{k}": (F.get(k), v) for b in SCRIPT["beats"] for k, v in b.get("uses", {}).items() if F.get(k) != v}
if bad:
    sys.exit(f"figures drifted from the script (recomputed, written in the script): {bad}")
for b in SCRIPT["beats"]:  # {name} in a title, sub or caption is filled from the recomputed values
    for k in ("title", "sub", "text"):
        if k in b:
            b[k] = b[k].format(**F)


def frac(name):
    a, n = F[name].split("/")
    return int(a), int(n)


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
    box(d, (70, 215, 700, 470), "policyd  x2 (hot standby)",
        ["ONNX Runtime, LeRobot ACT", "SCHED_RR 10, two users", "type policyd_t__run:", "two channels, nothing else"], BLUE)
    box(d, (1220, 215, 1850, 470), "armd",
        ["50 Hz timer pulse, SCHED_FIFO 50", "/dev/robot/arm0", "align + blend chunks", "hold if no chunk"], MINT)
    box(d, (70, 520, 700, 690), "camd", ["/dev/robot/cam0", "owns the camera link"], BLUE)
    d.line([(715, 340), (1195, 340)], fill=PAPER, width=5)
    d.polygon([(1195, 326), (1195, 354), (1215, 340)], fill=PAPER)
    d.text((960, 300), "message passing", font=font(32), fill=DIM, anchor="mm")
    d.text((960, 385), "sender pid from the kernel", font=font(28), fill=DIM, anchor="mm")
    d.line([(385, 475), (385, 515)], fill=PAPER, width=5)
    d.rounded_rectangle((760, 540, 1850, 690), 18, outline=AMBER, width=4)
    d.text((1305, 590), "SLM: starts each in its security type; restarts the dead", font=font(32), fill=AMBER, anchor="mm")
    d.text((1305, 640), "security policy compiled into the boot image", font=font(30), fill=DIM, anchor="mm")
    d.text((960, 760), "armd drives 2 x 9 servos over Dynamixel Protocol 2.0, every tick", font=font(30), fill=DIM, anchor="mm")


def latency(d):
    rows = [("Offline: simulator waits for the AI", *frac("ref"), DIM),
            ("25 ticks late, naive", *frac("naive"), RED),
            ("25 ticks late, newest chunk only", *frac("newest"), RED),
            ("QNX: aligned + blended, servo buses", *frac("sec"), MINT)]
    x0, x1, y = 700, 1760, 280
    for label, k, n, col in rows:
        d.text((x0 - 30, y + 30), label, font=font(38), fill=PAPER, anchor="rm")
        w = int((x1 - x0) * k / n)
        d.rectangle([x0, y, x0 + max(w, 6), y + 60], fill=col)
        d.text((x0 + max(w, 6) + 20, y + 30), f"{k}/{n}", font=font(40), fill=col, anchor="lm")
        y += 120
    d.text((960, 790), "Cube hand-over success, 50 episodes each. Top three: host simulator. Bottom: on QNX 8",
           font=font(30), fill=DIM, anchor="mm")


def bars(rows):
    """A card body of labelled bars: rows of (label, count, out of, colour)."""
    def draw(d):
        x0, x1, y = 760, 1700, 330
        for label, k, n, col in rows:
            d.text((x0 - 30, y + 35), label, font=font(40), fill=PAPER, anchor="rm")
            w = int((x1 - x0) * k / max(n, 1))
            d.rectangle([x0, y, x0 + max(w, 6), y + 70], fill=col)
            d.text((x0 + max(w, 6) + 20, y + 35), f"{k:,} of {n:,}", font=font(42), fill=col, anchor="lm")
            y += 150
    return draw


EXTRA = {"arch": arch, "latency": latency}
for beat in SCRIPT["beats"]:
    if beat["kind"] != "card":
        continue
    if beat.get("bars"):  # [["label", "value name with 'a of b' or 'a/b'", "mint|red|dim"], ...]
        cols = {"mint": MINT, "red": RED, "dim": DIM, "amber": AMBER}
        rows = [(lab, *[int(x.replace(",", "")) for x in re.split(r" of |/", F[name])], cols[c])
                for lab, name, c in beat["bars"]]
        EXTRA[beat["id"]] = bars(rows)
    card(beat, EXTRA.get(beat["id"]))
