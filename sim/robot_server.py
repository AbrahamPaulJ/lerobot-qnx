"""The robot side of lerobot-qnx: a MuJoCo ALOHA TransferCube scene that QNX drives over the network.

- UDP :7000  lockstep link to armd. Each STEP command advances physics by exactly one 20 ms tick with armd's joint
             targets and replies with joint positions, so simulated time follows QNX's 50 Hz clock. RESET starts an
             episode with a seed.
- TCP :7001  camera for policyd: renders the 'top' camera (480x640) of the latest state on request. Rendering runs in
             a separate process on a copy of the state, so the physics loop never waits for the renderer.
- TCP :7300/:7301  the two arms' servo buses (sim/servo_bus.py, Dynamixel Protocol 2.0) when armd runs with -B:
             armd writes goal positions and reads present positions over them, as it would on a real ALOHA. Physics
             then takes its joint targets from the servos' goal registers, not from the UDP command.
- UDP :7002  fault injection for the buses: "left drop 0.05", "right crc 0.02", "left overload 4", "left clear".
- Logs every tick (targets, joint positions, armd's mode/chunk age/holds, reward) to results/episodes/*.npz so runs
  can be checked and replayed as video.

usage: python robot_server.py [--bind 0.0.0.0] [--log ../results/episodes]
"""
import argparse
import multiprocessing as mp
import os
import signal
import sys
import socket
import struct
import time
from pathlib import Path

import numpy as np

SIM_MAGIC = 0x4C524F42
CAM_MAGIC = 0x434D4147
DOF = 14
CMD_FMT = "<8I14f"   # magic tick cmd arg mode chunk_age holds episode target[14]
STATE_FMT = "<2IiI14f"  # magic tick reward flags qpos[14]
MODES = ["WAIT", "RUN", "HOLD", "STOP", "FAULT"]


def camera_proc(shared, lock, port, bind):
    """Own MuJoCo instance; copies the physics loop's latest qpos/qvel, renders, serves frames over TCP."""
    from aloha_sim import AlohaSim

    sim = AlohaSim()
    sim.reset(seed=0)
    nq, nv = sim.physics.data.qpos.size, sim.physics.data.qvel.size
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((bind, port))
    srv.listen(4)
    print(f"camera: tcp {bind}:{port}", flush=True)
    parent = os.getppid()
    srv.settimeout(1.0)
    while True:
        if os.getppid() != parent:  # physics process gone: never serve stale frames
            return
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        conn.settimeout(None)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            while True:
                req = conn.recv(4)
                if len(req) < 4:
                    break
                with lock:
                    tick = int(shared[0])
                    state = np.array(shared[1:1 + nq + nv])
                with sim.physics.reset_context():
                    sim.physics.data.qpos[:] = state[:nq]
                    sim.physics.data.qvel[:] = state[nq:]
                img = sim.render()
                conn.sendall(struct.pack("<4I", CAM_MAGIC, tick, img.shape[0], img.shape[1]) + img.tobytes())
        except OSError:
            pass
        finally:
            conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7000)
    ap.add_argument("--cam-port", type=int, default=7001)
    ap.add_argument("--bus-port", type=int, default=7300, help="first servo-bus TCP port (0: no buses)")
    ap.add_argument("--wire-baud", type=int, default=1000000, help="delay bus replies by their time on a real wire (0: off)")
    ap.add_argument("--ctl-port", type=int, default=7002)
    ap.add_argument("--log", default=str(Path(__file__).resolve().parent.parent / "results" / "episodes"))
    a = ap.parse_args()
    # the servo-bus threads must answer within a few ms; Python's default 5 ms thread switch interval would make
    # them wait behind the physics loop
    sys.setswitchinterval(0.0002)

    from aloha_sim import AlohaSim

    sim = AlohaSim()
    sim.reset(seed=0)
    nq, nv = sim.physics.data.qpos.size, sim.physics.data.qvel.size
    ctx = mp.get_context("spawn")  # a forked child cannot reuse the parent's GL context
    shared = ctx.Array("d", 1 + nq + nv, lock=False)
    lock = ctx.Lock()
    cam = ctx.Process(target=camera_proc, args=(shared, lock, a.cam_port, a.bind), daemon=True)
    cam.start()
    # stop the camera process with us (it is a separate spawned process and would otherwise keep serving stale frames)
    signal.signal(signal.SIGTERM, lambda *_: (cam.terminate(), sys.exit(0)))

    buses = None
    if a.bus_port:
        from servo_bus import Buses
        buses = Buses(a.bus_port, a.bind, a.wire_baud)
        buses.reset(sim.qpos())

        def control():
            ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            ctl.bind((a.bind, a.ctl_port))
            while True:
                msg, src = ctl.recvfrom(256)
                try:
                    arm, what, *val = msg.decode().split()
                    buses.by_name(arm).inject(what, val[0] if val else 0)
                    ctl.sendto(b"ok\n", src)
                except (ValueError, KeyError, IndexError) as e:
                    ctl.sendto(f"error: {e}\n".encode(), src)

        import threading
        threading.Thread(target=control, daemon=True).start()

    def publish():
        with lock:
            shared[0] = sim.tick
            shared[1:1 + nq] = sim.physics.data.qpos
            shared[1 + nq:] = sim.physics.data.qvel

    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind((a.bind, a.port))
    print(f"robot: udp {a.bind}:{a.port}, logging to {a.log}", flush=True)
    Path(a.log).mkdir(parents=True, exist_ok=True)

    def new_log():
        # target: what drives the joints (with -B, the servos' goal registers); cmd_target: armd's command as sent
        return {k: [] for k in ("tick", "wall", "target", "cmd_target", "qpos", "mode", "chunk_age", "holds", "reward",
                                "catchup", "full_qpos", "events", "producer")}

    log, seed, episode = new_log(), None, 0
    t_last_print = 0.0

    def flush_log():
        if log["tick"]:
            name = f"{time.strftime('%Y%m%d-%H%M%S')}_seed{seed}.npz"  # unique across server restarts
            np.savez(Path(a.log) / name, **{k: np.array(v) for k, v in log.items()}, seed=seed,
                     success=sim.success, max_reward=sim.max_reward)
            print(f"robot: episode {episode} seed {seed}: {'SUCCESS' if sim.success else 'no success'} "
                  f"after {sim.tick} ticks (max reward {sim.max_reward}) -> {name}", flush=True)

    while True:
        data, addr = udp.recvfrom(256)
        if len(data) != struct.calcsize(CMD_FMT):
            continue
        f = struct.unpack(CMD_FMT, data)
        magic, tick, cmd, arg, mode, chunk_age, holds, ep = f[:8]
        target = np.array(f[8:], dtype=np.float32)
        cmd_target = target.copy()
        if magic != SIM_MAGIC:
            continue
        if cmd == 1:  # RESET
            flush_log()
            seed, episode = int(arg), (episode or 0) + 1
            qpos = sim.reset(seed=seed)
            if buses:
                buses.reset(qpos)
            log = new_log()
            log["full_qpos"].append(sim.physics.data.qpos.copy())  # initial scene
            print(f"robot: reset seed {seed}", flush=True)
        else:  # STEP: exactly one tick with armd's targets
            if tick < sim.tick:
                continue  # duplicate or reordered packet
            if tick - sim.tick > 25:  # we (re)started mid-run: adopt armd's clock instead of replaying it
                print(f"robot: resync clock {sim.tick} -> {tick}", flush=True)
                sim.tick = tick
            while sim.tick < tick:  # a command was lost: physics time must still follow QNX's clock
                sim.step(log["target"][-1] if log["target"] else target)
                log["catchup"].append(sim.tick)
            if buses and buses.active:  # armd -B: the servos' goal registers drive the joints, UDP is telemetry
                target = buses.targets()
            qpos = sim.step(target)
            if buses:
                buses.set_present(qpos)
                for arm in buses.arms:
                    while arm.events:
                        log["events"].append(f"{tick}: {arm.events.pop(0)[1]}")
            log["tick"].append(tick)
            log["wall"].append(time.time())
            log["target"].append(target)
            log["cmd_target"].append(cmd_target)
            log["qpos"].append(qpos)
            log["mode"].append(mode)
            log["producer"].append(arg)  # pid of the policy process whose chunk is newest
            log["chunk_age"].append(chunk_age)
            log["holds"].append(holds)
            log["reward"].append(sim.reward)
            log["full_qpos"].append(sim.physics.data.qpos.copy())  # whole scene incl. the cube, for replay video
            if time.time() - t_last_print > 1.0:
                t_last_print = time.time()
                print(f"robot: tick {sim.tick:4d} mode {MODES[mode] if mode < len(MODES) else str(mode):5s} chunk age "
                      f"{chunk_age:3d} holds {holds:3d} reward {sim.reward}", flush=True)
        publish()
        udp.sendto(struct.pack(STATE_FMT, SIM_MAGIC, sim.tick, sim.reward, 0, *qpos.tolist()), addr)


if __name__ == "__main__":
    main()
