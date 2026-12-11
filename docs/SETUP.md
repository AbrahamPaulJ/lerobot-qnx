# Setup notes and pitfalls

Host: Ubuntu 24.04 under WSL2 on Windows 11 (QNX supports Ubuntu hosts; WSL2 works). Everything below runs inside
Ubuntu.

## QNX SDP 8.0
- Request the free non-commercial licence (QNX Everywhere), then in the myQNX License Manager **accept and deploy**
  it to your own account. Until it is deployed, the Software Center download page asks for a serial number.
- Install QNX Software Center 2.0.4 for Linux (`qnx-setup-2.0.4-*-linux.run`; it shows the licence in a text pager,
  so run it in a terminal). Its GUI runs under WSLg.
- Install SDP 8.0, patchset 8.0.6 and `com.qnx.qnx800.host.mkqnximage` into `~/qnx800`. The command line tool
  `qnxsoftwarecenter_clt` can do it, but needs `-myqnx.user/-myqnx.password` for every download.
- `source ~/qnx800/qnxsdp-env.sh` before building. On the target, `uname` still reports 8.0.0 after the patchset (a
  known QNX issue).

## QEMU target
- `mkqnximage --type=qemu --arch=x86_64 --cpu=4 --ram=4G --data-size=1500 --ssh-ident=<key>.pub` (see
  `scripts/vm.sh`). The default image (2 CPUs, 1 GB, 63 MB `/data`) is too small for the model.
- Networking uses the libvirt bridge `virbr0`: `qemu-bridge-helper` must be setuid root and
  `/etc/qemu/bridge.conf` must contain `allow virbr0`. QNX's `check-net` script reports this.
- The image has no `apk` and no `slm`: `scripts/build-qnx.sh` copies `slm` from the SDP into `/data/lerobot/bin`.

## ONNX Runtime for QNX
- QNX publishes packages at `https://repo.oss.qnx.com/<version>/{core,extra}/x86_64/` (apk v2: gzip tar segments).
  The 8.0.5 `extra` repository has `onnxruntime` 1.24.4. Some dependencies (abseil, re2, flatbuffers, ICU) are only
  in 8.0.3. `tools/fetch_apks.py` resolves the dependency closure across both and unpacks the packages.
- **Call ONNX Runtime from C, not C++.** The QNX package brings its own `libc++.so.1`; a C++ program built with
  the SDP links `libc++.so.2`. With both C++ runtimes in one process, the first exception inside ONNX Runtime
  crashes the program.
- Link `libonnxruntime.so` by full path. Adding the sysroot's lib directory with `-L` makes the linker pick the
  wrong `libc++`.
- QNX's ONNX packages print duplicate "Schema error" lines when they load (libonnx and ONNX Runtime both register
  the operator schemas). They are harmless.

## Host simulator
- `MUJOCO_GL=egl`. Physics takes about 2 ms per 20 ms tick; rendering the 480x640 camera takes about 80 ms in
  software GL, so the camera renders only on request, in a spawned process (a forked child cannot reuse the
  parent's GL context).
- Install torchvision from the PyTorch CPU index, like torch itself; mixing indexes breaks `import torchvision`.
- Keep the host idle while measuring. Host load raises the policy's latency, and above ~30 ticks the task fails.

## Shell pitfalls we hit
- `pidin -p name` exits 0 even when nothing matches: grep its output instead.
- Kill a spawned camera process along with its server (`scripts/robot-restart.sh` frees the ports with `fuser -k`).
  Otherwise it keeps serving frozen frames.
- Run on-target tests against a second armd on its own path (`-n /dev/robot/test0`) and stop only that instance.
