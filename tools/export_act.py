"""Export a pretrained LeRobot ACT policy to a single self-contained ONNX graph and check parity.

The graph takes raw observations and returns real (unnormalised) actions, so the QNX runner needs no Python:
  inputs : image  float32 [1, 3, H, W] in [0, 1] (camera "top"),  state float32 [1, S] (joint positions)
  output : actions float32 [1, chunk, A]  (joint targets for the next `chunk` control ticks)

usage (WSL, ~/lerobot-env):  python export_act.py --repo lerobot/act_aloha_sim_transfer_cube_human --out act.onnx
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn

from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.policies.factory import make_pre_post_processors


def find_stats(pipeline):
    """Return the normaliser/unnormaliser stats dict held by a LeRobot processor pipeline."""
    for step in getattr(pipeline, "steps", []):
        stats = getattr(step, "stats", None)
        if stats:
            return stats
    raise RuntimeError("no stats found in processor pipeline")


def as_t(x):
    return torch.as_tensor(np.asarray(x), dtype=torch.float32)


class ExportedACT(nn.Module):
    def __init__(self, policy, pre_stats, post_stats, image_key, state_key):
        super().__init__()
        self.model = policy.model
        self.image_key, self.state_key = image_key, state_key
        self.register_buffer("img_mean", as_t(pre_stats[image_key]["mean"]).reshape(1, -1, 1, 1))
        self.register_buffer("img_std", as_t(pre_stats[image_key]["std"]).reshape(1, -1, 1, 1))
        self.register_buffer("st_mean", as_t(pre_stats[state_key]["mean"]).reshape(1, -1))
        self.register_buffer("st_std", as_t(pre_stats[state_key]["std"]).reshape(1, -1))
        self.register_buffer("act_mean", as_t(post_stats["action"]["mean"]).reshape(1, 1, -1))
        self.register_buffer("act_std", as_t(post_stats["action"]["std"]).reshape(1, 1, -1))

    def forward(self, image, state):
        img = (image - self.img_mean) / (self.img_std + 1e-8)
        st = (state - self.st_mean) / (self.st_std + 1e-8)
        batch = {"observation.state": st, "observation.images": [img]}
        actions = self.model(batch)[0]
        return actions * self.act_std + self.act_mean


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="lerobot/act_aloha_sim_transfer_cube_human")
    ap.add_argument("--out", default="act.onnx")
    args = ap.parse_args()

    policy = ACTPolicy.from_pretrained(args.repo).eval()
    pre, post = make_pre_post_processors(policy.config, pretrained_path=args.repo)
    pre_stats, post_stats = find_stats(pre), find_stats(post)
    image_key = next(iter(policy.config.image_features))
    state_key = "observation.state"
    c, h, w = policy.config.image_features[image_key].shape
    s = policy.config.robot_state_feature.shape[0]
    print(f"image {image_key} {c}x{h}x{w}, state {s}, chunk {policy.config.chunk_size}")

    wrapper = ExportedACT(policy, pre_stats, post_stats, image_key, state_key).eval()
    g = torch.Generator().manual_seed(0)
    image = torch.rand(1, c, h, w, generator=g)
    state = torch.randn(1, s, generator=g) * 0.2

    with torch.no_grad():
        ref_wrapper = wrapper(image, state)
        # reference through LeRobot's own pipeline (pre -> chunk -> post)
        batch = pre({image_key: image.clone(), state_key: state.clone()})
        ref_lerobot = post(policy.predict_action_chunk(batch))
    d_pipe = (ref_wrapper - ref_lerobot).abs().max().item()
    print(f"wrapper vs LeRobot pipeline max |diff| = {d_pipe:.2e}")

    torch.onnx.export(wrapper, (image, state), args.out, input_names=["image", "state"],
                      output_names=["actions"], opset_version=17, dynamo=False)
    import onnxruntime as ort
    sess = ort.InferenceSession(args.out, providers=["CPUExecutionProvider"])
    out = sess.run(None, {"image": image.numpy(), "state": state.numpy()})[0]
    d_onnx = np.abs(out - ref_wrapper.numpy()).max()
    print(f"onnx vs torch max |diff| = {d_onnx:.2e}; output {out.shape}")

    meta = {"repo": args.repo, "image_key": image_key, "image_shape": [c, h, w], "state_dim": s,
            "chunk": policy.config.chunk_size, "action_dim": int(out.shape[-1]),
            "parity": {"wrapper_vs_lerobot": d_pipe, "onnx_vs_torch": float(d_onnx)}}
    Path(args.out).with_suffix(".json").write_text(json.dumps(meta, indent=1))
    np.savez(Path(args.out).with_suffix(".golden.npz"), image=image.numpy(), state=state.numpy(), actions=out)
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
