#!/bin/bash
# Host-side Python env for exporting LeRobot policies to ONNX and running the MuJoCo sim (WSL Ubuntu).
# Versions are pinned to the set every result in this repo was measured with (Dec 2026). Unpinned, a fresh install
# on Dec 10 got PyPI's default torchvision next to the CPU build of torch and failed with
# "operator torchvision::nms does not exist": torch and torchvision must both come from the PyTorch CPU index.
set -e
python3 -m venv ~/lerobot-env
source ~/lerobot-env/bin/activate
pip install -q --upgrade pip
pip install -q "torch==2.15.0+cpu" "torchvision==0.29.2+cpu" --index-url https://download.pytorch.org/whl/cpu
pip install -q "lerobot[aloha]==0.7.0" "gym-aloha==0.1.5" "mujoco==3.8.1" "numpy==2.2.6" "onnx==1.23.2" \
  "onnxruntime==1.32.0" "onnxscript==0.7.2"
python -c "import torch, torchvision, lerobot, onnxruntime; print('torch', torch.__version__, '| torchvision', torchvision.__version__, '| lerobot', lerobot.__version__, '| ort', onnxruntime.__version__)"
du -sh ~/lerobot-env
