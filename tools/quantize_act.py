"""Quantise an exported ACT policy (tools/export_act.py) to int8 and check it against the float model.

Calibration and test inputs are real observations: the float policy is rolled out in the simulator (synchronous,
new chunk every 25 ticks) and every 10th tick's camera image + joint state is kept. Calibration seeds and test
seeds are disjoint, so the accuracy check is on observations the quantiser never saw.

usage (WSL): ~/lerobot-env/bin/python tools/quantize_act.py --model ~/lerobot-qnx/act.onnx --out ~/lerobot-qnx/act.int8.onnx
             [--task gym_aloha/AlohaTransferCube-v0] [--calib-seeds 2000-2005] [--test-seeds 3000-3002]
Writes <out> and <out>.json (action error in radians, plus host CPU time per inference for both models, which is
only a hint for what to try on QNX, not a QNX measurement).
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))


def seeds(spec):
    a, b = spec.split("-")
    return list(range(int(a), int(b) + 1))


def collect(model, task, seed_list, every=10):
    os.environ["ALOHA_TASK"] = task
    from aloha_sim import MAX_STEPS, AlohaSim, to_policy_image
    sess = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    sim = AlohaSim()
    obs = []
    for s in seed_list:
        q = sim.reset(seed=s)
        chunk, t0 = None, 0
        for t in range(MAX_STEPS):
            img = to_policy_image(sim.render())
            if t % every == 0:
                obs.append({"image": img, "state": q[None].astype(np.float32)})
            if chunk is None or t - t0 >= 25:
                chunk, t0 = sess.run(None, {"image": img, "state": q[None]})[0][0], t
            q = sim.step(chunk[t - t0])
            if sim.success:
                break
    return obs


class Reader:
    def __init__(self, obs):
        self.it = iter(obs)

    def get_next(self):
        return next(self.it, None)


def timed(sess, obs, n=8):
    sess.run(None, obs[0])
    t = time.perf_counter()
    for o in obs[:n]:
        sess.run(None, o)
    return (time.perf_counter() - t) / n * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--task", default="gym_aloha/AlohaTransferCube-v0")
    ap.add_argument("--calib-seeds", default="2000-2005")
    ap.add_argument("--test-seeds", default="3000-3002")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--ops", default="", help="only quantise these op types, e.g. Conv (default: all supported)")
    ap.add_argument("--calib", choices=["minmax", "percentile", "entropy"], default="minmax")
    a = ap.parse_args()
    from onnxruntime.quantization import CalibrationMethod, QuantFormat, QuantType, quantize_static
    from onnxruntime.quantization.shape_inference import quant_pre_process

    calib = collect(a.model, a.task, seeds(a.calib_seeds))
    test = collect(a.model, a.task, seeds(a.test_seeds))
    print(f"observations: {len(calib)} calibration, {len(test)} test", flush=True)

    pre = a.out + ".pre.onnx"
    quant_pre_process(a.model, pre, skip_symbolic_shape=True)
    quantize_static(pre, a.out, Reader(calib), quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8,
                    calibrate_method={"minmax": CalibrationMethod.MinMax, "percentile": CalibrationMethod.Percentile,
                                      "entropy": CalibrationMethod.Entropy}[a.calib],
                    op_types_to_quantize=a.ops.split(",") if a.ops else None,
                    # flush the calibrator's per-tensor outputs every 8 observations: it otherwise keeps every
                    # intermediate tensor of every observation in RAM (~3 GB for 240 camera images)
                    extra_options={"CalibMaxIntermediateOutputs": 8})
    os.remove(pre)

    so = ort.SessionOptions()
    so.intra_op_num_threads = a.threads
    f32 = ort.InferenceSession(a.model, so, providers=["CPUExecutionProvider"])
    i8 = ort.InferenceSession(a.out, so, providers=["CPUExecutionProvider"])
    err = [np.abs(f32.run(None, o)[0] - i8.run(None, o)[0]) for o in test]
    first = np.array([e[0, :25].max() for e in err])  # the part of a chunk that is actually executed first
    rep = {
        "model": a.model, "out": a.out, "task": a.task, "ops": a.ops or "all", "calib": a.calib, "calib_obs": len(calib), "test_obs": len(test),
        "size_mb": [round(os.path.getsize(a.model) / 1e6, 1), round(os.path.getsize(a.out) / 1e6, 1)],
        "abs_err_rad_mean": float(np.mean([e.mean() for e in err])),
        "abs_err_rad_max": float(max(e.max() for e in err)),
        "abs_err_rad_first25_p95": float(np.percentile(first, 95)),
        "host_ms_per_inference_f32_int8": [round(timed(f32, test), 1), round(timed(i8, test), 1)],
    }
    Path(a.out + ".json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
