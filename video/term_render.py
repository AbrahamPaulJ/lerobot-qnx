"""Draw a captured QNX terminal session (term_capture.py) as video: each command appears at the moment it ran and its
output at the moment it returned. Only presentation is added (font, colours, highlighting of a few words), and one field is cut: the status page's
"last inference NNN ms" (the QNX licence does not let us publish timings of QNX's ONNX Runtime package).

usage: python video/term_render.py captures/failover.json work/clips/term_failover.mp4 [--speed 1.0]
"""
import argparse
import json
import re

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1584, 892, 30
BG, FG, DIM, PROMPT = (13, 17, 23), (214, 220, 226), (120, 130, 140), (124, 245, 196)
HIGHLIGHT = [(r"producer pid \d+ \(switches [1-9]\d*\)", (255, 196, 64)), (r"producer pid \d+", (130, 200, 255)),
             (r"held 0 ticks", (124, 245, 196)), (r"SUCCESS", (124, 245, 196)), (r"kill -9 \d+", (255, 110, 100)),
             (r"terminated by uncaught signal 9", (255, 110, 100)), (r"mode RUN", (124, 245, 196)),
             (r"\b50f\b", (255, 196, 64)), (r"\b1000\s*$", (130, 200, 255))]


def font(size):
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", size)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("capture")
    ap.add_argument("out")
    ap.add_argument("--title", default="QNX 8 target (QEMU): ssh root@qnx")
    ap.add_argument("--size", type=int, default=23)
    a = ap.parse_args()
    cap = json.load(open(a.capture))
    for e in cap["events"]:
        e["out"] = re.sub(r"last inference \d+ ms; ", "", e["out"])
    f, fb = font(a.size), ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", a.size)
    lh = int(a.size * 1.45)
    max_lines = (H - 70) // lh
    cols = int((W - 32) // (a.size * 0.602))

    def wrap(ln):  # like a terminal: hard wrap at the window width
        return [ln[i:i + cols] for i in range(0, max(len(ln), 1), cols)]
    end = cap["events"][-1]["done"] + 2.5

    def lines_at(t):
        out = []
        for e in cap["events"]:
            if e["t"] > t:
                break
            out += [("cmd", x) for x in wrap("# " + e["cmd"])]
            if e["done"] <= t:
                out += [("out", x) for ln in e["out"].splitlines() for x in wrap(ln)]
        return out[-max_lines:]

    with imageio.get_writer(a.out, fps=FPS, codec="libx264", quality=8, macro_block_size=1) as w:
        for i in range(int(end * FPS)):
            t = i / FPS
            im = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(im)
            d.rectangle([0, 0, W, 36], fill=(30, 36, 44))
            for k, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
                d.ellipse([14 + k * 24, 11, 28 + k * 24, 25], fill=c)
            d.text((96, 8), a.title, font=f, fill=DIM)
            y = 50
            for kind, ln in lines_at(t):
                if kind == "cmd" and ln.startswith("# "):
                    d.text((16, y), ln[:2], font=fb, fill=PROMPT)
                    d.text((16 + d.textlength("# ", font=fb), y), ln[2:], font=fb, fill=FG)
                elif kind == "cmd":
                    d.text((16, y), ln, font=fb, fill=FG)
                else:
                    d.text((16, y), ln, font=f, fill=FG)
                    for pat, col in HIGHLIGHT:  # recolour matching words in place
                        for m in re.finditer(pat, ln):
                            x = 16 + d.textlength(ln[: m.start()], font=f)
                            d.text((x, y), m.group(0), font=fb, fill=col)
                y += lh
            if int(t * 2) % 2 == 0:  # cursor
                d.rectangle([16, y + 2, 16 + a.size * 0.6, y + lh - 4], fill=FG)
            w.append_data(np.asarray(im))
    print(f"{a.out}: {end:.1f} s from {a.capture}")


if __name__ == "__main__":
    main()
