"""Thin wrapper over gym-aloha's TransferCube MuJoCo scene: physics stepped per control tick, camera rendered on
demand (rendering is ~80 ms in software GL, physics ~2 ms per 20 ms tick, so we never render unless asked).

Matches what LeRobot's ACT policy saw in training: agent_pos = 14 joint positions, top camera 480x640 RGB,
action = 14 absolute joint targets, 50 Hz control.
"""
import os

os.environ.setdefault("MUJOCO_GL", "egl")

import gymnasium as gym  # noqa: E402
import gym_aloha  # noqa: E402,F401  (registers the envs)
import numpy as np  # noqa: E402

CONTROL_HZ = 50
MAX_STEPS = 400
SUCCESS_REWARD = 4  # TransferCube: 4 = cube lifted by the left arm after the hand-over


class AlohaSim:
    def __init__(self, task=None):
        # ALOHA_TASK picks the scene for every tool (robot server, replay, host eval): TransferCube or Insertion
        task = task or os.environ.get("ALOHA_TASK", "gym_aloha/AlohaTransferCube-v0")
        self._gym = gym.make(task, obs_type="pixels_agent_pos")
        self.dm = self._gym.unwrapped._env
        self.physics = self.dm.physics
        self.task = self.dm.task
        self.n_sub = self.dm._n_sub_steps
        self.tick = 0
        self.reward = 0
        self.max_reward = 0

    def reset(self, seed=None):
        self._gym.reset(seed=seed)
        self.tick, self.reward, self.max_reward = 0, 0, 0
        return self.qpos()

    def qpos(self):
        return np.asarray(self.task.get_qpos(self.physics), dtype=np.float32)

    def step(self, action):
        """Advance one 20 ms control tick with absolute joint targets (14,)."""
        self.task.before_step(np.asarray(action, dtype=np.float64), self.physics)
        for _ in range(self.n_sub):
            self.physics.step()
        self.task.after_step(self.physics)
        self.tick += 1
        self.reward = int(self.task.get_reward(self.physics))
        self.max_reward = max(self.max_reward, self.reward)
        return self.qpos()

    @property
    def success(self):
        return self.max_reward >= SUCCESS_REWARD

    def render(self, camera="top", height=480, width=640):
        return self.physics.render(height=height, width=width, camera_id=camera)


def to_policy_image(rgb_hwc_uint8):
    """HWC uint8 -> 1x3xHxW float32 in [0,1], the exported model's input."""
    return (rgb_hwc_uint8.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
