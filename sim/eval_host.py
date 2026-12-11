"""Host evaluation of the exported ONNX ACT policy in the TransferCube sim.

Two execution models:
  --latency 0   synchronous: the sim waits for every inference (how LeRobot evaluates; reference success rate)
  --latency L   asynchronous, like the QNX pipeline: inference runs continuously beside the 50 Hz loop and a chunk
                computed from the observation at tick t0 becomes usable only at t0+L.
                --mode aligned  executes chunk[t - t0]  (latency-compensated; what armd on QNX does)
                --mode naive    executes chunk[t - ready_at] (starts the chunk from its beginning when it arrives)
                If the newest chunk runs out (t - t0 >= chunk length) the arm holds its last target.

usage: python eval_host.py --model ~/lerobot-qnx/act.onnx --episodes 50 --latency 50 --mode aligned --out r.json
"""
import argparse
import json
import time

import numpy as np
import onnxruntime as ort

from aloha_sim import MAX_STEPS, AlohaSim, to_policy_image


def run_episode(sess, sim, seed, latency, mode, replan, ens_k=0.01, outage=None, max_step=0.0, ramp=0):
    """max_step: per-tick joint target limit like armd's -m (0 = none); ramp: on every takeover (first chunk, and
    after any hold) blend from the current pose to the policy's target over this many ticks (0 = none)."""
    qpos = sim.reset(seed=seed)
    st = {"applied": qpos.copy(), "was_live": False, "ramp_i": None, "ramp_from": None, "max_arm_step": 0.0}
    arm = np.r_[0:6, 7:13]

    def drive(target, live):
        if not live:
            target = st["applied"]  # hold where the arm was last sent (armd holds its last sent target)
        elif ramp and not st["was_live"]:
            st["ramp_from"], st["ramp_i"] = st["applied"].copy(), 0
        if live and st["ramp_i"] is not None:
            a = (st["ramp_i"] + 1) / ramp
            target = st["ramp_from"] + a * (np.asarray(target) - st["ramp_from"])
            st["ramp_i"] = None if st["ramp_i"] + 1 >= ramp else st["ramp_i"] + 1
        st["was_live"] = live
        if np.any(max_step):
            target = st["applied"] + np.clip(np.asarray(target) - st["applied"], -max_step, max_step)
        st["applied"] = np.array(target, dtype=np.float64)
        q_before = np.array(sim_q[0])
        q = sim.step(target)
        sim_q[0] = np.array(q)
        st["max_arm_step"] = max(st["max_arm_step"], float(np.abs(sim_q[0] - q_before)[arm].max()))
        return q

    sim_q = [np.array(qpos)]
    active = None  # (t0, ready_at, chunk)
    pending = None  # (t0, ready_at, chunk) computed but not yet "arrived"
    last_target = qpos.copy()
    holds = 0

    def infer(q):
        image = to_policy_image(sim.render())
        return sess.run(None, {"image": image, "state": q[None]})[0][0]

    arrived = []  # every chunk that has arrived: (t0, chunk), for temporal ensembling
    for t in range(MAX_STEPS):
        if latency == 0:
            if active is None or t - active[0] >= replan:
                active = (t, t, infer(qpos))
                arrived.append((active[0], active[2]))
        else:
            if pending is not None and t >= pending[1]:
                active, pending = pending, None
                arrived.append((active[0], active[2]))
            if outage and outage[0] <= t < outage[1]:
                pending = None  # policy process dead: in-flight result lost, nothing new computed
            elif pending is None:  # policy process starts its next inference right away
                pending = (t, t + latency, infer(qpos))
        if mode == "ensemble" and arrived:
            # ACT temporal ensembling (Zhao et al. 2023): average every chunk's prediction for tick t,
            # weights exp(-k*i) with i = 0 for the oldest prediction; indices aligned to each chunk's own t0
            preds = [c[t - t0] for t0, c in arrived if 0 <= t - t0 < len(c)]
            if preds:
                w = np.exp(-ens_k * np.arange(len(preds)))
                target = (np.asarray(preds) * w[:, None]).sum(0) / w.sum()
                last_target = target
                qpos = drive(target, True)
                if sim.success:
                    break
                continue
        live = False
        if active is None:
            target, holds = last_target, holds + 1
        else:
            t0, ready_at, chunk = active
            k = (t - t0) if (latency == 0 or mode == "aligned") else (t - ready_at)
            if k < len(chunk):
                target, live = chunk[k], True
            else:
                target, holds = last_target, holds + 1
        last_target = target
        qpos = drive(target, live)
        if sim.success:
            break
    return {"seed": seed, "success": sim.success, "max_reward": sim.max_reward, "ticks": sim.tick, "holds": holds,
            "max_arm_step": round(st["max_arm_step"], 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--episodes", type=int, default=20)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--latency", type=int, default=0, help="inference latency in 20 ms ticks (0 = synchronous)")
    ap.add_argument("--mode", choices=["aligned", "naive", "ensemble"], default="aligned")
    ap.add_argument("--ens-k", type=float, default=0.01, help="ensemble weight decay (ACT default 0.01)")
    ap.add_argument("--replan", type=int, default=100, help="synchronous mode: ticks between chunks")
    ap.add_argument("--outage", default="", help="START:END ticks with no policy (simulated crash + restart)")
    ap.add_argument("--max-steps", type=int, default=0, help="override episode length")
    ap.add_argument("--task", default="", help="gym id, e.g. gym_aloha/AlohaInsertion-v0 (default: TransferCube)")
    ap.add_argument("--max-step", default="0", help="per-tick joint target limit, rad (armd -m; 0 = none), or 'servo': "
                    "each joint's Dynamixel top speed at 12 V (ViperX 300: XM540-W270 30 rpm = 0.063 rad/tick for "
                    "waist..wrist angle, XM430-W350 46 rpm = 0.096 for wrist rotate; gripper is in normalised units: 0.25)")
    ap.add_argument("--ramp", type=int, default=0, help="takeover ramp in ticks (0 = none)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if a.max_step == "servo":
        a.max_step = np.array(([0.063] * 5 + [0.096, 0.25]) * 2)
    else:
        a.max_step = float(a.max_step)
    sess = ort.InferenceSession(a.model, providers=["CPUExecutionProvider"])
    sim = AlohaSim(a.task or None)
    if a.max_steps:
        global MAX_STEPS
        MAX_STEPS = a.max_steps
    results = []
    for ep in range(a.episodes):
        t0 = time.time()
        r = run_episode(sess, sim, a.seed0 + ep, a.latency, a.mode, a.replan, a.ens_k,
                        tuple(map(int, a.outage.split(":"))) if a.outage else None, a.max_step, a.ramp)
        results.append(r)
        print(f"ep {ep} seed {r['seed']}: {'SUCCESS' if r['success'] else 'fail'} (max reward {r['max_reward']}, "
              f"{r['ticks']} ticks, holds {r['holds']}, max arm step {r['max_arm_step']:.3f} rad, {time.time() - t0:.0f}s)", flush=True)
    n_ok = sum(r["success"] for r in results)
    steps = [r["max_arm_step"] for r in results]
    print(f"latency {a.latency} mode {a.mode} max_step {np.asarray(a.max_step).tolist()} ramp {a.ramp}: success {n_ok}/{len(results)} = "
          f"{n_ok / len(results):.0%}; max arm step per episode: median {np.median(steps):.3f}, worst {max(steps):.3f} rad")
    if a.out:
        with open(a.out, "w") as f:
            json.dump({"task": a.task or "gym_aloha/AlohaTransferCube-v0", "latency": a.latency, "mode": a.mode, "replan": a.replan, "max_step": np.asarray(a.max_step).tolist(), "ramp": a.ramp,
                       "success": n_ok, "episodes": len(results), "runs": results}, f, indent=1)


if __name__ == "__main__":
    main()
