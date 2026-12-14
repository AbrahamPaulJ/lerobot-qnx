"""Replay a logged QNX run as video: every frame is the logged scene state at that 20 ms tick, rendered offline, with
armd's own telemetry (mode, chunk age, holds) burned in. Nothing is re-simulated or staged.

usage: python render_episode.py ../results/episodes/ep003_seed1002.npz out.mp4 [--camera angle] [--width 960]
"""
import argparse
import os

os.environ.setdefault("MUJOCO_GL", "egl")

import imageio.v2 as imageio  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from aloha_sim import AlohaSim  # noqa: E402

MODES = ["WAIT", "RUN", "HOLD", "STOP", "FAULT"]
MODE_RGB = {"WAIT": (200, 200, 200), "RUN": (80, 220, 120), "HOLD": (255, 170, 40), "STOP": (255, 80, 80),
            "FAULT": (255, 80, 200)}


def font(size):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("out")
    ap.add_argument("--camera", default="angle")
    ap.add_argument("--width", type=int, default=640)  # model offscreen buffer is 640 wide
    ap.add_argument("--title", default="LeRobot ACT policy on QNX 8  |  armd 50 Hz")
    ap.add_argument("--until", type=int, default=0, help="stop this many ticks after the first success (0: whole log)")
    ap.add_argument("--max-ticks", type=int, default=0, help="never render more than this many ticks (0: no cap)")
    ap.add_argument("--fault", default="", help="fault_demo result JSON: caption the kill and the takeover")
    ap.add_argument("--kills", default="", help="JSON list of {tick, pid}, one per kill -9 in this episode: caption "
                                                "each kill and count kills and takeovers")
    a = ap.parse_args()

    d = np.load(a.episode, allow_pickle=True)
    full = d["full_qpos"]
    sim = AlohaSim()
    sim.reset(seed=int(d["seed"]))
    names = [sim.physics.model.id2name(i, "camera") for i in range(sim.physics.model.ncam)]
    cam = a.camera if a.camera in names else names[0]
    h = int(a.width * 3 / 4)
    f_big, f_small = font(18), font(15)
    n = len(d["tick"])
    kill_tick = takeover_tick = kill_pid = None
    if a.fault:  # captions come from the run's own records, not from assumptions
        import json
        fj = json.load(open(a.fault))
        kill_tick, kill_pid = fj["kill_at"], fj["killed_pid"]
        kill_all = bool(fj.get("kill_all"))
        later = [x["tick"] for x in fj["timeline"] if x["tick"] > kill_tick and str(x["producer"]) != str(kill_pid)]
        takeover_tick = later[0] if later else None  # first status sample (0.5 s) showing the new producer
        if "producer" in d.files and len(d["producer"]):  # per-tick producer pid logged by the simulator: exact
            prod, ticks = d["producer"], d["tick"]
            sw = [int(ticks[i]) for i in range(1, len(prod))
                  if ticks[i] >= kill_tick and prod[i] != prod[i - 1] and prod[i] != 0 and prod[i - 1] != 0]
            takeover_tick = sw[0] if sw else None
    kills, switch_ticks = [], []
    if a.kills:  # a kill-loop episode: kills from the script's own record, takeovers from the per-tick producer pid
        import json
        kills = sorted(int(x["tick"]) for x in json.load(open(a.kills)))
        prod, ticks = d["producer"], d["tick"]
        switch_ticks = [int(ticks[i]) for i in range(1, len(prod))
                        if prod[i] != prod[i - 1] and prod[i] != 0 and prod[i - 1] != 0]
    with imageio.get_writer(a.out, fps=50, codec="libx264", quality=8, macro_block_size=8) as w:
        last = len(full)
        if a.until and (d["reward"] >= 4).any():
            last = min(last, int(np.argmax(d["reward"] >= 4)) + 1 + a.until)
        if a.max_ticks:
            last = min(last, a.max_ticks + 1)
        for i in range(last):
            with sim.physics.reset_context():
                sim.physics.data.qpos[:] = full[i]
            img = Image.fromarray(sim.physics.render(height=h, width=a.width, camera_id=cam))
            dr = ImageDraw.Draw(img)
            k = min(max(i - 1, 0), n - 1)  # full_qpos[0] is the reset state, then one entry per tick
            mode = MODES[int(d["mode"][k])] if n else "WAIT"
            tick = int(d["tick"][k]) + 1 if n and i else 0
            dr.rectangle([0, 0, a.width, 44], fill=(0, 0, 0))
            dr.text((12, 8), a.title, font=f_big, fill=(255, 255, 255))
            dr.rectangle([0, h - 40, a.width, h], fill=(0, 0, 0))
            status = (f"t={tick / 50:5.2f}s  tick {tick:4d}   chunk age {int(d['chunk_age'][k]):3d}   "
                      f"held {int(d['holds'][k]):3d}   reward {int(d['reward'][k])}")
            dr.text((12, h - 32), status, font=f_small, fill=(230, 230, 230))
            dr.rounded_rectangle([a.width - 90, h - 34, a.width - 8, h - 6], 6, fill=MODE_RGB[mode])
            dr.text((a.width - 80, h - 30), mode, font=f_small, fill=(0, 0, 0))
            if kill_tick is not None and kill_tick <= tick < kill_tick + 200:
                took = takeover_tick is not None and tick >= takeover_tick
                if kill_all:
                    msg = "SLM restarted the policies: control resumes" if took else "kill -9 both policy processes: armd holds the arm"
                else:
                    msg = "standby policy took over: the arm keeps working" if took else f"kill -9 the active policy process (pid {kill_pid})"
                dr.rectangle([0, 50, a.width, 78], fill=(20, 120, 60) if took else (180, 30, 30))
                dr.text((12, 55), msg, font=f_small, fill=(255, 255, 255))
            if kills:
                nk, nt = sum(t <= tick for t in kills), sum(t <= tick for t in switch_ticks)
                recent = nk and tick - max(t for t in kills if t <= tick) < 40
                dr.rectangle([0, 50, a.width, 78], fill=(180, 30, 30) if recent else (20, 120, 60) if nk else (40, 40, 40))
                dr.text((12, 55), f"kill -9 of the active policy: {nk}   standby takeovers: {nt}", font=f_small,
                        fill=(255, 255, 255))
            w.append_data(np.asarray(img))
    print(f"{a.out}: {last} frames, camera {cam} (cameras: {names}), seed {int(d['seed'])}, "
          f"success {bool(d['success'])}")


if __name__ == "__main__":
    main()
