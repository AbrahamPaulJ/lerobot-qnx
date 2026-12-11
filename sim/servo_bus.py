"""Emulated ALOHA servo buses: Dynamixel Protocol 2.0, one TCP stream per arm, for armd's bus driver (src/dxl.c).

Each ALOHA arm (ViperX 300 6DOF puppet) has 9 X-series servos on one 1 Mbps bus:
  ID 1 waist, 2 shoulder, 3 shoulder (shadow), 4 elbow, 5 elbow (shadow), 6 forearm roll, 7 wrist angle,
  8 wrist rotate, 9 gripper.
The shadow servos get the same goal as their partner (on the real arm their drive mode is set to reverse).
Each emulated servo has the X-series control-table fields armd uses: model number, torque enable, hardware error
status, goal position, present position, present temperature. Positions are raw 0..4095 (2048 = 0 rad), so the
policy sees the bus's quantisation (0.0015 rad per step). The gripper motor angle maps to ALOHA's normalised gripper
value with ACT's PUPPET_GRIPPER_JOINT_OPEN/CLOSE constants, as on the real robot.

Implemented: PING, READ, WRITE, REBOOT, SYNC_READ, SYNC_WRITE. A servo whose torque is off does not move (its joint
holds its present position). Fault injection (robot_server's control port, or set directly): drop a reply, corrupt
a reply's CRC, raise a hardware error on one servo (alert bit in every status; torque switches off, like a real
X-series servo's shutdown; REBOOT clears it). With wire_baud set, replies are delayed by their time on a real wire.
"""
import random
import socket
import struct
import threading
import time

import numpy as np

PING, READ, WRITE, REBOOT, STATUS, SYNC_READ, SYNC_WRITE = 0x01, 0x02, 0x03, 0x08, 0x55, 0x82, 0x83
ADDR_MODEL, ADDR_TORQUE, ADDR_HW_ERROR, ADDR_GOAL, ADDR_PRESENT, ADDR_TEMP = 0, 64, 70, 116, 132, 146
MODEL_XM430_W350 = 1020
ERR_ALERT = 0x80
GRIP_OPEN, GRIP_CLOSE = 1.4910, -0.6213  # ACT/ALOHA PUPPET_GRIPPER_JOINT_OPEN / CLOSE (motor angle, rad)
# servo ID -> joint index within the arm (0..6 = waist, shoulder, elbow, forearm roll, wrist angle, wrist rotate, gripper)
JOINT_OF_ID = {1: 0, 2: 1, 3: 1, 4: 2, 5: 2, 6: 3, 7: 4, 8: 5, 9: 6}
MASTER_IDS = [1, 2, 4, 6, 7, 8, 9]


def crc16(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def build(pid, inst, params=b""):
    body = bytearray([inst])
    for b in params:
        body.append(b)
        if len(body) >= 4 and body[-3:] == b"\xff\xff\xfd" and len(body) - 1 >= 3:
            body.append(0xFD)
    pkt = bytearray(b"\xff\xff\xfd\x00") + bytes([pid]) + struct.pack("<H", len(body) + 2) + body
    return bytes(pkt + struct.pack("<H", crc16(pkt)))


def parse(buf):
    """-> (packet tuple or None, bytes consumed). packet = (id, inst, params)"""
    h = buf.find(b"\xff\xff\xfd\x00")
    if h < 0:
        return None, max(0, len(buf) - 3)
    if h > 0:
        return None, h
    if len(buf) < 7:
        return None, 0
    n = struct.unpack_from("<H", buf, 5)[0]
    if n < 3 or n > 512:
        return None, 1
    total = 7 + n
    if len(buf) < total:
        return None, 0
    if crc16(buf[:total - 2]) != struct.unpack_from("<H", buf, total - 2)[0]:
        return ("crc", None, None), total
    raw, params = buf[8:total - 2], bytearray()
    for i, b in enumerate(raw):
        j = i + 8
        if b == 0xFD and j >= 10 and buf[j - 1] == 0xFD and buf[j - 2] == 0xFF and buf[j - 3] == 0xFF:
            continue
        params.append(b)
    return (buf[4], buf[7], bytes(params)), total


def joint_to_raw(j, v):
    rad = GRIP_CLOSE + v * (GRIP_OPEN - GRIP_CLOSE) if j == 6 else v
    return int(min(4095, max(0, round(2048 + rad * 4096 / (2 * np.pi)))))


def raw_to_joint(j, p):
    rad = (p - 2048) * (2 * np.pi) / 4096
    return (rad - GRIP_CLOSE) / (GRIP_OPEN - GRIP_CLOSE) if j == 6 else rad


class Servo:
    def __init__(self, sid):
        self.t = bytearray(256)  # control table
        self.id = sid
        struct.pack_into("<H", self.t, ADDR_MODEL, MODEL_XM430_W350)
        self.t[7] = sid
        self.t[ADDR_TEMP] = 34

    def get(self, addr, n):
        return bytes(self.t[addr:addr + n])

    def u32(self, addr):
        return struct.unpack_from("<i", self.t, addr)[0]

    def set_u32(self, addr, v):
        struct.pack_into("<i", self.t, addr, int(v))

    @property
    def torque(self):
        return self.t[ADDR_TORQUE] == 1

    @property
    def error(self):
        return ERR_ALERT if self.t[ADDR_HW_ERROR] else 0


class ArmBus:
    """One arm's bus: a TCP server that speaks Protocol 2.0 for 9 servos."""

    def __init__(self, name, port, bind="0.0.0.0", wire_baud=0):
        self.name, self.port, self.bind, self.wire_baud = name, port, bind, wire_baud
        self.servos = {i: Servo(i) for i in JOINT_OF_ID}
        self.lock = threading.Lock()
        self.drop_p = self.crc_p = 0.0
        self.stats = {"packets": 0, "dropped": 0, "corrupted": 0, "crc_errors_rx": 0}
        self.events = []  # (time, text) for the episode log
        self.connected = False  # a controller (armd -B) is on the bus
        threading.Thread(target=self._serve, daemon=True, name=f"bus-{name}").start()

    # ---- the simulation side ----
    def set_present(self, arm_q):
        """arm_q: 7 joint values (radians, gripper normalised) after a physics step."""
        with self.lock:
            for sid, j in JOINT_OF_ID.items():
                self.servos[sid].set_u32(ADDR_PRESENT, joint_to_raw(j, float(arm_q[j])))

    def reset(self, arm_q):
        with self.lock:
            for sid, j in JOINT_OF_ID.items():
                raw = joint_to_raw(j, float(arm_q[j]))
                self.servos[sid].set_u32(ADDR_PRESENT, raw)
                self.servos[sid].set_u32(ADDR_GOAL, raw)

    def targets(self):
        """7 joint targets for the physics step: the goal of each master servo, or its present position if its
        torque is off (an unpowered servo does not drive the joint)."""
        with self.lock:
            out = np.zeros(7, dtype=np.float32)
            for j, sid in enumerate(MASTER_IDS):
                s = self.servos[sid]
                out[j] = raw_to_joint(j, s.u32(ADDR_GOAL if s.torque else ADDR_PRESENT))
            return out

    def inject(self, what, value):
        with self.lock:
            if what == "drop":
                self.drop_p = float(value)
            elif what == "crc":
                self.crc_p = float(value)
            elif what in ("overload", "overheat"):
                s = self.servos[int(value)]
                s.t[ADDR_HW_ERROR] = 0x20 if what == "overload" else 0x04
                s.t[ADDR_TORQUE] = 0  # X-series shutdown: torque off on a hardware error
            elif what == "clear":
                self.drop_p = self.crc_p = 0.0
            self.events.append((time.time(), f"{self.name}: {what} {value}"))

    # ---- the bus side ----
    def _serve(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.bind, self.port))
        srv.listen(1)
        print(f"servo bus {self.name}: tcp {self.bind}:{self.port} (Dynamixel 2.0, IDs 1-9)", flush=True)
        while True:
            conn, peer = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connected = True
            print(f"servo bus {self.name}: controller connected from {peer[0]}", flush=True)
            buf = b""
            try:
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    buf += data
                    while True:
                        pkt, used = parse(buf)
                        buf = buf[used:]
                        if pkt is None and used == 0:
                            break
                        if pkt is None:
                            continue
                        if pkt[0] == "crc":
                            self.stats["crc_errors_rx"] += 1
                            continue
                        out = self._handle(*pkt)
                        if out:
                            if self.wire_baud:
                                time.sleep(len(out) * 10 / self.wire_baud)
                            conn.sendall(out)
            except OSError:
                pass
            finally:
                conn.close()
                self.connected = False
                print(f"servo bus {self.name}: controller disconnected", flush=True)

    def _status(self, s, params=b""):
        with_p = build(s.id, STATUS, bytes([s.error]) + params)
        self.stats["packets"] += 1
        if random.random() < self.drop_p:
            self.stats["dropped"] += 1
            return b""
        if random.random() < self.crc_p:
            self.stats["corrupted"] += 1
            return with_p[:-1] + bytes([with_p[-1] ^ 0x5A])
        return with_p

    def _handle(self, pid, inst, p):
        with self.lock:
            if inst == SYNC_WRITE and pid == 0xFE and len(p) >= 4:
                addr, n = struct.unpack_from("<HH", p, 0)
                k = 4
                while k + 1 + n <= len(p):
                    s = self.servos.get(p[k])
                    if s:
                        s.t[addr:addr + n] = p[k + 1:k + 1 + n]
                    k += 1 + n
                return b""
            if inst == SYNC_READ and pid == 0xFE and len(p) >= 4:
                addr, n = struct.unpack_from("<HH", p, 0)
                return b"".join(self._status(self.servos[i], self.servos[i].get(addr, n))
                                for i in p[4:] if i in self.servos)
            s = self.servos.get(pid)
            if s is None:
                return b""  # no servo with that ID: silence, like a real bus
            if inst == PING:
                return self._status(s, struct.pack("<HB", MODEL_XM430_W350, 46))
            if inst == READ and len(p) == 4:
                addr, n = struct.unpack("<HH", p)
                return self._status(s, s.get(addr, n))
            if inst == WRITE and len(p) >= 2:
                addr = struct.unpack_from("<H", p, 0)[0]
                if addr == ADDR_TORQUE and p[2:3] == b"\x01" and s.t[ADDR_HW_ERROR]:
                    return self._status(s)  # cannot enable torque while a hardware error is latched
                s.t[addr:addr + len(p) - 2] = p[2:]
                return self._status(s)
            if inst == REBOOT:
                s.t[ADDR_HW_ERROR] = 0
                s.t[ADDR_TORQUE] = 0
                self.events.append((time.time(), f"{self.name}: servo {pid} rebooted"))
                return self._status(s)
            return b""


class Buses:
    """Both arms. Joint order matches ALOHA's 14-dim qpos/action: left arm 0..6, right arm 7..13."""

    def __init__(self, port=7300, bind="0.0.0.0", wire_baud=0):
        self.arms = [ArmBus("left", port, bind, wire_baud), ArmBus("right", port + 1, bind, wire_baud)]

    @property
    def active(self):
        """the buses drive the joints only while a controller is connected to both"""
        return all(arm.connected for arm in self.arms)

    def reset(self, qpos):
        for a, arm in enumerate(self.arms):
            arm.reset(qpos[7 * a:7 * a + 7])

    def set_present(self, qpos):
        for a, arm in enumerate(self.arms):
            arm.set_present(qpos[7 * a:7 * a + 7])

    def targets(self):
        return np.concatenate([arm.targets() for arm in self.arms])

    def by_name(self, name):
        return self.arms[0 if name == "left" else 1]
