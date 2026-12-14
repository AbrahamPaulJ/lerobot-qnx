/* armd: the real-time half of lerobot-qnx.
 *
 * - A control thread at high SCHED_FIFO priority wakes on a QNX timer pulse every 20 ms (50 Hz), picks the action
 *   meant for this tick from the newest policy chunk (latency-aligned: action k of a chunk computed from the
 *   observation at tick t0 is meant for tick t0+k), limits each joint to its servo's top speed, sends it to the
 *   robot and reads back joint positions. If the chunk has run out (policy late, crashed or restarting) the arm
 *   HOLDS its last target. Whenever the policy takes over (first chunk of an episode, or after HOLD, STOP or
 *   FAULT) armd blends from where the arm is to the policy's target over a short ramp instead of jumping.
 * - A resource manager owns /dev/robot/arm0: `cat` gives a status page, `echo reset 7 > /dev/robot/arm0` resets
 *   the episode, `stop` / `run` gate the policy (writing needs root: the path is 0644). policyd opens the same
 *   path read-only and talks with private messages (ARM_GET_OBS, ARM_PUT_CHUNK) over QNX message passing, so the
 *   policy never touches the robot link. A chunk that is not whole or holds a NaN is refused.
 *
 * - armd locks all its memory (mlockall) so no tick takes a page fault, and the control thread's wait for the timer
 *   pulse has a kernel timeout (TimerTimeout): if a pulse is ever 3 periods late, the status page counts it.
 * - With -B, the joints are driven over two Dynamixel Protocol 2.0 servo buses (one per ALOHA arm, src/dxl.c):
 *   each tick armd writes goal positions (Sync Write) and reads present positions (Sync Read). A bus that stops
 *   answering, or a servo that raises a hardware error, puts the arm in FAULT until the operator writes "run";
 *   armd then reboots the faulted servo and switches its torque back on. The UDP link then only advances simulated
 *   time and reports the task reward.
 *
 * usage: armd [-s sim_ip] [-p port] [-B left_bus,right_bus] [-P prio] [-m max_step_rad] [-r ramp_ticks] [-k ens_k]
 *             [-n path] [-E] [-d]
 *        -m: one limit for every joint (rad per 20 ms tick); default: each joint's Dynamixel top speed (SERVO_STEP)
 *        -r: takeover ramp length in ticks (default 25, 0 = off)
 *        bus: a serial device (a U2D2 on real hardware, e.g. /dev/serusb1) or tcp:HOST:PORT (sim/servo_bus.py)
 */
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

struct _iofunc_ocb;
#define RESMGR_OCB_T struct _iofunc_ocb
#define IOFUNC_OCB_T struct _iofunc_ocb
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/socket.h>
#include <sys/stat.h>

#include "dxl.h"
#include "lerobot_qnx.h"

#define PULSE_TICK (_PULSE_CODE_MINAVAIL + 1)
#define ENS_MAX 8

static struct {
    pthread_mutex_t lock;   /* QNX mutexes use priority inheritance by default */
    uint32_t episode, tick, mode;
    int link_up, reset_pending, reset_seed;
    float qpos[ARM_DOF], last_target[ARM_DOF];
    /* recent policy chunks, oldest first (temporal ensembling); chunk_* describe the newest */
    int chunk_valid, ring_n, ens_used;
    int was_live, ramp_i;   /* policy drove the last tick; ticks into the current takeover ramp (-1 = none) */
    float ramp_from[ARM_DOF];
    struct { uint32_t t0, len; float a[ARM_CHUNK_MAX][ARM_DOF]; } ring[ENS_MAX];
    uint32_t chunk_t0, chunk_len, chunk_infer_ms, chunk_latency, chunk_arrived;
    pid_t producer;         /* sender of the newest chunk (from the kernel's message info, not from the message) */
    pid_t first_pid;        /* before the first chunk: the policy asked to compute it (the first one that asked) */
    uint32_t first_tick;
    uint32_t producer_switches;
    /* counters (per episode unless noted) */
    uint32_t chunks_ok, chunks_refused, holds, clamps, link_timeouts, overruns;
    uint32_t chunks_malformed; /* since start: not whole, or a value that is not a number */
    uint64_t latency_sum;
    int32_t reward, max_reward;
    /* servo buses (-B) */
    int fault_active, clear_fault;
    char fault_msg[96];
    uint32_t bus_faults, servo_misses;
    /* real-time hygiene (since start): memory locked; timer pulses that did not arrive within 3 periods */
    int mem_locked;
    uint32_t pulse_timeouts;
    struct { uint32_t answered, crc_errors, timeouts, bad; uint8_t alert_id; uint8_t hw; } busst[2];
} g = {.lock = PTHREAD_MUTEX_INITIALIZER};

static struct {
    const char *sim_ip, *path;
    int port, prio, debug, ensemble;
    float max_step[ARM_DOF], ens_k;
    int ramp;
    int nbus;
    char bus_spec[2][64];
} cfg = {.sim_ip = "192.168.122.1", .path = ARM_PATH, .port = 7000, .prio = 50, .ensemble = 1, .ens_k = 0.01f,
         .ramp = 25};

/* Per-joint speed limit, rad per 20 ms tick, per arm: the no-load top speed of the ALOHA puppet arm's servos at
 * 12 V. ViperX 300 6DOF: XM540-W270 (30 rpm = 3.14 rad/s = 0.063 rad/tick) for waist, shoulder, elbow, forearm
 * roll and wrist angle; XM430-W350 (46 rpm = 4.8 rad/s = 0.096 rad/tick) for wrist rotate. The gripper target is in
 * the policy's normalised units, so it keeps the old envelope (0.25). Until Dec 9 every joint had 0.25 rad/tick
 * (12.5 rad/s), which let late chunks snap the arm (docs/DESIGN.md, "Motion smoothness"). */
static const float SERVO_STEP[7] = {0.063f, 0.063f, 0.063f, 0.063f, 0.063f, 0.096f, 0.25f};

static int sock = -1;

static void logf_(const char* fmt, ...) {
    char line[256];
    int n = snprintf(line, sizeof line, "armd: ");
    va_list ap;
    va_start(ap, fmt);
    n += vsnprintf(line + n, sizeof line - (size_t)n - 1, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof line - 2) n = (int)sizeof line - 2;
    line[n++] = '\n';
    write(STDERR_FILENO, line, (size_t)n); /* one write per line: threads never interleave */
}

static const char* mode_name(uint32_t m) {
    static const char* n[] = {"WAIT", "RUN", "HOLD", "STOP", "FAULT"};
    return m < 5 ? n[m] : "?";
}

/* ---------------- servo buses (Dynamixel Protocol 2.0, one per arm) ---------------- */

/* ViperX 300 6DOF puppet arm, as on ALOHA: IDs 1..9, shoulder and elbow each have a shadow servo (3, 5) that gets
 * the same goal. MASTER[j] is the servo read for joint j (waist, shoulder, elbow, forearm roll, wrist angle,
 * wrist rotate, gripper); JOINT[id] maps every servo to its joint. */
static const uint8_t ALL_IDS[9] = {1, 2, 3, 4, 5, 6, 7, 8, 9};
static const uint8_t MASTER[7] = {1, 2, 4, 6, 7, 8, 9};
static const int JOINT[10] = {-1, 0, 1, 1, 2, 2, 3, 4, 5, 6};
#define GRIP_OPEN 1.4910f   /* ACT/ALOHA PUPPET_GRIPPER_JOINT_OPEN (motor angle, rad) */
#define GRIP_CLOSE (-0.6213f)
#define BUS_TIMEOUT_MS 8
#define BUS_LOST_TICKS 5    /* no reply from a whole arm for this many ticks (100 ms) = FAULT */

static dxl_bus_t bus[2];
static int bus_miss_streak[2];
static const char* const ARM_NAME[2] = {"left", "right"};

static int32_t joint_to_pos(int j, float v) {
    return dxl_rad_to_pos(j == 6 ? GRIP_CLOSE + v * (GRIP_OPEN - GRIP_CLOSE) : v);
}
static float pos_to_joint(int j, int32_t p) {
    float r = dxl_pos_to_rad(p);
    return j == 6 ? (r - GRIP_CLOSE) / (GRIP_OPEN - GRIP_CLOSE) : r;
}

static int bus_setup(void) {
    for (int b = 0; b < cfg.nbus; b++) {
        if (dxl_open(&bus[b], cfg.bus_spec[b]) != 0) {
            logf_("bus %s (%s): open failed: %s", ARM_NAME[b], cfg.bus_spec[b], strerror(errno));
            return -1;
        }
        int found = 0;
        uint16_t model = 0;
        for (int i = 0; i < 9; i++) found += dxl_ping(&bus[b], ALL_IDS[i], &model, 50) >= 0;
        uint8_t on = 1;
        for (int i = 0; i < 9; i++) dxl_write(&bus[b], ALL_IDS[i], DXL_ADDR_TORQUE_ENABLE, &on, 1, 50);
        logf_("bus %s (%s): %d/9 servos answered (model %u), torque on", ARM_NAME[b], cfg.bus_spec[b], found, model);
    }
    return 0;
}

static void bus_write_goals(const float* target) {
    for (int b = 0; b < cfg.nbus; b++) {
        uint8_t data[9 * 4];
        for (int i = 0; i < 9; i++) {
            int j = JOINT[ALL_IDS[i]];
            int32_t p = joint_to_pos(j, target[7 * b + j]);
            memcpy(data + 4 * i, &p, 4); /* little-endian, like the bus */
        }
        dxl_sync_write(&bus[b], DXL_ADDR_GOAL_POSITION, 4, ALL_IDS, data, 9);
    }
}

/* read present positions into q (joints that did not answer keep their value); note hardware alerts.
 * Both arms' buses are independent, so both requests go out first and the replies are collected after. */
static void bus_read(float* q, int* answered, uint8_t* alert_id, uint8_t* hw) {
    uint8_t data[2][7 * 4], err[2][7];
    for (int b = 0; b < cfg.nbus; b++) dxl_sync_read_send(&bus[b], DXL_ADDR_PRESENT_POSITION, 4, MASTER, 7);
    long deadline = dxl_deadline(BUS_TIMEOUT_MS);
    for (int b = 0; b < cfg.nbus; b++)
        answered[b] = dxl_sync_read_collect(&bus[b], 4, MASTER, 7, data[b], err[b], deadline);
    for (int b = 0; b < cfg.nbus; b++) {
        if (answered[b] < 7 && answered[b] >= 0) { /* one retry for the servos that did not answer */
            uint8_t ids[7], d2[7 * 4], e2[7];
            int idx[7], m = 0;
            for (int i = 0; i < 7; i++) if (err[b][i] == 0xFF) { idx[m] = i; ids[m++] = MASTER[i]; }
            bus[b].retries++;
            dxl_sync_read(&bus[b], DXL_ADDR_PRESENT_POSITION, 4, ids, m, d2, e2, BUS_TIMEOUT_MS / 2);
            for (int k = 0; k < m; k++) {
                if (e2[k] == 0xFF) continue;
                err[b][idx[k]] = e2[k];
                memcpy(data[b] + 4 * idx[k], d2 + 4 * k, 4);
                answered[b]++;
            }
        }
        alert_id[b] = 0;
        hw[b] = 0;
        for (int i = 0; i < 7; i++) {
            if (err[b][i] == 0xFF) continue;
            int32_t p;
            memcpy(&p, data[b] + 4 * i, 4);
            q[7 * b + i] = pos_to_joint(i, p);
            if ((err[b][i] & DXL_ERR_ALERT) && !alert_id[b]) {
                alert_id[b] = MASTER[i];
                dxl_read(&bus[b], MASTER[i], DXL_ADDR_HARDWARE_ERROR, &hw[b], 1, BUS_TIMEOUT_MS);
            }
        }
    }
}

static const char* hw_name(uint8_t hw) {
    if (hw & DXL_HW_OVERLOAD) return "overload";
    if (hw & DXL_HW_OVERHEATING) return "overheating";
    if (hw & DXL_HW_SHOCK) return "electrical shock";
    if (hw & DXL_HW_ENCODER) return "encoder";
    if (hw & DXL_HW_INPUT_VOLTAGE) return "input voltage";
    return "unknown";
}

/* with g.lock held */
static void enter_fault(const char* fmt, ...) {
    if (g.fault_active) return;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g.fault_msg, sizeof g.fault_msg, fmt, ap);
    va_end(ap);
    g.fault_active = 1;
    g.bus_faults++;
    g.mode = ARM_MODE_FAULT;
    g.chunk_valid = g.ring_n = 0;
    logf_("FAULT: %s (holding; write \"run\" to /dev/robot/arm0 to recover)", g.fault_msg);
}

/* operator wrote "run" after a fault: reboot servos that raised an alert, torque back on (control thread, unlocked) */
/* After a FAULT: reboot faulted servos and switch torque back on, without a snap. A servo whose torque was off
 * (X-series shut down on its hardware error) sagged under gravity, so its old goal is no longer where the joint is:
 * switching torque on with that goal would jerk the joint back at full speed (found by the fault campaign: 0.21 rad
 * in one tick, 3.3x the servo's limit). So for each rebooted joint, every servo of that joint gets its present
 * position as goal first, and q_now returns it: armd holds there and the next takeover ramps from it.
 * Only rebooted joints: every other servo kept its torque and keeps its goal. (Re-seating all of them, the first
 * version of this fix, released a gripper that was squeezing the cube: its goal is meant to differ from where the
 * object stops it.) */
static void bus_recover(float* q_now) {
    uint8_t on = 1;
    for (int b = 0; b < cfg.nbus; b++) {
        int rebooted[7] = {0};
        for (int i = 0; i < 9; i++) {
            uint8_t hw = 0;
            if (dxl_read(&bus[b], ALL_IDS[i], DXL_ADDR_HARDWARE_ERROR, &hw, 1, 20) >= 0 && hw) {
                dxl_reboot(&bus[b], ALL_IDS[i], 50);
                rebooted[JOINT[ALL_IDS[i]]] = 1;
                logf_("bus %s: servo %u rebooted (hardware error 0x%02x %s)", ARM_NAME[b], ALL_IDS[i], hw, hw_name(hw));
            }
        }
        for (int k = 0; k < 7; k++) {
            int32_t p;
            if (rebooted[k] && dxl_read(&bus[b], MASTER[k], DXL_ADDR_PRESENT_POSITION, &p, 4, 20) >= 0)
                q_now[7 * b + k] = pos_to_joint(k, p);
        }
        for (int i = 0; i < 9; i++) {
            int k = JOINT[ALL_IDS[i]];
            if (!rebooted[k]) continue;
            int32_t p = joint_to_pos(k, q_now[7 * b + k]);
            dxl_write(&bus[b], ALL_IDS[i], DXL_ADDR_GOAL_POSITION, &p, 4, 20);
        }
        for (int i = 0; i < 9; i++) dxl_write(&bus[b], ALL_IDS[i], DXL_ADDR_TORQUE_ENABLE, &on, 1, 20);
        bus_miss_streak[b] = 0;
    }
}

/* ---------------- robot link (UDP, lockstep with our clock) ---------------- */

static int link_open(void) {
    sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) return -1;
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons((uint16_t)cfg.port)};
    if (inet_pton(AF_INET, cfg.sim_ip, &a.sin_addr) != 1) return -1;
    if (connect(sock, (struct sockaddr*)&a, sizeof a) < 0) return -1;
    return 0;
}

static void set_rcv_timeout(long ms) {
    struct timeval tv = {.tv_sec = ms / 1000, .tv_usec = (ms % 1000) * 1000};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
}

/* send one command and wait for the state reply for `tick`; stale replies (older ticks) are drained */
static int link_xfer(const sim_cmd_t* c, sim_state_t* s, uint32_t want_tick, long timeout_ms) {
    if (send(sock, c, sizeof *c, 0) != (ssize_t)sizeof *c) return -1;
    set_rcv_timeout(timeout_ms);
    for (;;) {
        ssize_t n = recv(sock, s, sizeof *s, 0);
        if (n < 0) return -1; /* timeout */
        if (n == (ssize_t)sizeof *s && s->magic == SIM_MAGIC && s->tick == want_tick) return 0;
    }
}

/* ---------------- control thread: 50 Hz on a timer pulse ---------------- */

static void do_reset(void) {
    sim_cmd_t c = {.magic = SIM_MAGIC, .cmd = SIM_CMD_RESET, .arg = (uint32_t)g.reset_seed};
    sim_state_t s;
    g.reset_pending = 0;
    pthread_mutex_unlock(&g.lock);
    int rc = link_xfer(&c, &s, 0, 5000);
    float q[ARM_DOF];
    memcpy(q, s.qpos, sizeof q);
    if (rc == 0 && cfg.nbus) { /* on the buses, the arm's pose is what the servos report */
        int answered[2];
        uint8_t alert[2], hw[2];
        bus_read(q, answered, alert, hw);
    }
    pthread_mutex_lock(&g.lock);
    if (rc != 0) { logf_("reset: robot did not answer (%s)", strerror(errno)); return; }
    g.episode++;
    g.tick = 0;
    g.mode = g.fault_active ? ARM_MODE_FAULT : ARM_MODE_WAIT; /* a reset does not clear a latched fault */
    g.link_up = 1;
    memcpy(g.qpos, q, sizeof g.qpos);
    memcpy(g.last_target, q, sizeof g.last_target);
    g.chunk_valid = g.ring_n = g.ens_used = 0;
    g.was_live = 0;
    g.ramp_i = -1;
    g.producer = 0;
    g.first_pid = 0;
    g.producer_switches = 0;
    g.chunks_ok = g.chunks_refused = g.holds = g.clamps = g.link_timeouts = g.overruns = 0;
    g.latency_sum = 0;
    g.reward = g.max_reward = 0;
    logf_("episode %u reset (seed %d)", g.episode, g.reset_seed);
}

static void control_step(void) {
    float target[ARM_DOF];
    uint32_t s_tick = g.tick; /* state index: joint positions after s_tick steps */

    if (g.mode < ARM_MODE_STOP && g.chunk_valid) {
        /* every chunk's prediction for this tick, aligned to the tick its observation was taken at; ACT temporal
         * ensembling weights them exp(-k*i), i = 0 for the oldest prediction (Zhao et al., 2023) */
        float sum[ARM_DOF] = {0}, wsum = 0;
        int used = 0;
        for (int i = cfg.ensemble ? 0 : g.ring_n - 1; i < g.ring_n; i++) {
            int64_t k = (int64_t)s_tick - (int64_t)g.ring[i].t0;
            if (k < 0 || k >= (int64_t)g.ring[i].len) continue;
            float w = expf(-cfg.ens_k * (float)used++);
            for (int j = 0; j < ARM_DOF; j++) sum[j] += w * g.ring[i].a[k][j];
            wsum += w;
        }
        g.ens_used = used;
        if (used) {
            for (int j = 0; j < ARM_DOF; j++) target[j] = sum[j] / wsum;
            g.mode = ARM_MODE_RUN;
        } else {
            memcpy(target, g.last_target, sizeof target);
            g.mode = ARM_MODE_HOLD;
            g.holds++;
        }
    } else {
        memcpy(target, g.last_target, sizeof target); /* WAIT, STOP or FAULT: hold */
    }
    /* takeover ramp: when the policy starts driving the arm (first chunk, or after a hold), blend from the held
     * pose to the policy's target over cfg.ramp ticks, so a late or freshly restarted policy cannot snap the arm */
    int live = g.mode == ARM_MODE_RUN;
    if (live && !g.was_live && cfg.ramp > 1) {
        memcpy(g.ramp_from, g.last_target, sizeof g.ramp_from);
        g.ramp_i = 0;
    }
    if (!live) g.ramp_i = -1;
    if (live && g.ramp_i >= 0) {
        float a = (float)(g.ramp_i + 1) / (float)cfg.ramp;
        for (int j = 0; j < ARM_DOF; j++) target[j] = g.ramp_from[j] + a * (target[j] - g.ramp_from[j]);
        g.ramp_i = g.ramp_i + 1 >= cfg.ramp ? -1 : g.ramp_i + 1;
    }
    g.was_live = live;
    /* safety envelope: no joint target moves faster than its servo can */
    for (int j = 0; j < ARM_DOF; j++) {
        float d = target[j] - g.last_target[j], m = cfg.max_step[j];
        if (d > m) { target[j] = g.last_target[j] + m; g.clamps++; }
        else if (d < -m) { target[j] = g.last_target[j] - m; g.clamps++; }
    }
    memcpy(g.last_target, target, sizeof target);

    sim_cmd_t c = {.magic = SIM_MAGIC, .tick = s_tick, .cmd = SIM_CMD_STEP, .arg = (uint32_t)g.producer, .mode = g.mode,
                   .chunk_age = g.chunk_valid ? s_tick - g.chunk_t0 : 0, .holds = g.holds, .episode = g.episode};
    memcpy(c.target, target, sizeof target);
    sim_state_t s;
    float q[ARM_DOF];
    memcpy(q, g.qpos, sizeof q);
    pthread_mutex_unlock(&g.lock);
    /* servo buses: goals out, present positions back (the read also tells us the goals were taken), then the
     * simulator advances one tick. On a real arm the last step is simply 20 ms of wall-clock time passing. */
    int answered[2] = {7, 7};
    uint8_t alert[2] = {0, 0}, hw[2] = {0, 0};
    if (cfg.nbus) {
        bus_write_goals(target);
        bus_read(q, answered, alert, hw);
    }
    int rc = link_xfer(&c, &s, s_tick + 1, 15);
    pthread_mutex_lock(&g.lock);
    g.tick = s_tick + 1;
    if (rc == 0) {
        if (!cfg.nbus) memcpy(q, s.qpos, sizeof q);
        g.reward = s.reward;
        if (s.reward > g.max_reward) g.max_reward = s.reward;
    } else {
        g.link_timeouts++;
    }
    memcpy(g.qpos, q, sizeof g.qpos);
    for (int b = 0; b < cfg.nbus; b++) {
        g.busst[b].answered = (uint32_t)answered[b];
        g.busst[b].crc_errors = bus[b].crc_errors;
        g.busst[b].timeouts = bus[b].timeouts;
        g.busst[b].bad = bus[b].bad_packets;
        if (answered[b] < 7) g.servo_misses += (uint32_t)(7 - answered[b]);
        bus_miss_streak[b] = answered[b] <= 0 ? bus_miss_streak[b] + 1 : 0;
        if (bus_miss_streak[b] >= BUS_LOST_TICKS)
            enter_fault("%s arm bus: no servo answered for %d ticks", ARM_NAME[b], BUS_LOST_TICKS);
        if (alert[b]) {
            g.busst[b].alert_id = alert[b];
            g.busst[b].hw = hw[b];
            enter_fault("%s arm servo %u: hardware error 0x%02x (%s)", ARM_NAME[b], alert[b], hw[b], hw_name(hw[b]));
        }
    }
}

static void* control_thread(void* arg) {
    (void)arg;
    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, cfg.prio, PULSE_TICK, 0);
    timer_t tid;
    if (chid < 0 || coid < 0 || timer_create(CLOCK_MONOTONIC, &ev, &tid) != 0) {
        logf_("timer setup failed: %s", strerror(errno));
        exit(1);
    }
    struct itimerspec its = {.it_value = {0, ARM_PERIOD_NS}, .it_interval = {0, ARM_PERIOD_NS}};
    timer_settime(tid, 0, &its, NULL);
    logf_("control loop %d Hz at priority %d", ARM_HZ, cfg.prio);

    struct timespec prev = {0, 0};
    for (;;) {
        struct _pulse p;
        /* watchdog: the kernel unblocks us if the timer pulse is 3 periods late (it never should be) */
        uint64_t wd = 3ull * ARM_PERIOD_NS;
        TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &wd, NULL);
        if (MsgReceivePulse(chid, &p, sizeof p, NULL) < 0) {
            if (errno == ETIMEDOUT) {
                pthread_mutex_lock(&g.lock);
                if (g.pulse_timeouts++ < 5) logf_("timer pulse late by more than 3 periods");
                pthread_mutex_unlock(&g.lock);
            }
            continue;
        }
        if (p.code != PULSE_TICK) continue;
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        pthread_mutex_lock(&g.lock);
        if (prev.tv_sec && (now.tv_sec - prev.tv_sec) * 1000000000L + (now.tv_nsec - prev.tv_nsec) > 2 * ARM_PERIOD_NS)
            g.overruns++; /* a whole period was skipped: our loop ran late */
        prev = now;
        if (g.clear_fault) { /* operator wrote "run" during a FAULT */
            g.clear_fault = 0;
            float q_now[ARM_DOF];
            memcpy(q_now, g.last_target, sizeof q_now);
            pthread_mutex_unlock(&g.lock);
            if (cfg.nbus) bus_recover(q_now);
            pthread_mutex_lock(&g.lock);
            memcpy(g.last_target, q_now, sizeof q_now); /* hold where the arm is; the takeover ramps from here */
            g.fault_active = 0;
            g.fault_msg[0] = 0;
            for (int b = 0; b < 2; b++) g.busst[b].alert_id = g.busst[b].hw = 0;
            g.mode = ARM_MODE_WAIT;
            logf_("fault cleared by operator");
            prev.tv_sec = 0;
        }
        if (g.reset_pending) { do_reset(); prev.tv_sec = 0; } /* a reset blocks on purpose: not an overrun */
        else if (g.link_up) control_step();
        pthread_mutex_unlock(&g.lock);
    }
    return NULL;
}

/* ---------------- policy messages (ARM_GET_OBS / ARM_PUT_CHUNK) ---------------- */

static int policy_msg(message_context_t* ctp, int code, unsigned flags, void* handle) {
    (void)flags;
    (void)handle;
    if (code == ARM_GET_OBS) {
        arm_obs_t o;
        pthread_mutex_lock(&g.lock);
        o.episode = g.episode;
        o.tick = g.tick;
        o.mode = g.link_up ? g.mode : ARM_MODE_STOP;
        o.chunk_age = g.chunk_valid ? g.tick - g.chunk_t0 : ARM_AGE_NONE;
        o.producer = g.producer;
        /* Before an episode's first chunk nobody is the producer, and until Dec 14 every policy then computed at
         * once, sharing the CPUs, so the first chunk took about twice as long. Now the first policy that asks is
         * named as producer and the others wait; if it has delivered nothing after 60 ticks, the next one that
         * asks is named. The pid is the kernel's (message info), as for chunks. */
        if (!g.chunk_valid && g.link_up && g.mode < ARM_MODE_STOP) {
            if (!g.first_pid || g.tick - g.first_tick >= 60) { g.first_pid = ctp->info.pid; g.first_tick = g.tick; }
            o.producer = g.first_pid;
        }
        o.quiet = g.chunk_valid ? g.tick - g.chunk_arrived : ARM_AGE_NONE;
        memcpy(o.qpos, g.qpos, sizeof o.qpos);
        pthread_mutex_unlock(&g.lock);
        MsgReply(ctp->rcvid, EOK, &o, sizeof o);
        return 0;
    }
    if (code == ARM_PUT_CHUNK) {
        static arm_put_chunk_t m; /* single-threaded dispatch: one message at a time */
        /* A chunk is taken only if it is whole and every value is a number. The sender is a learned model's
         * runtime: a short message would leave the previous chunk's values in the tail, and a NaN passes every
         * comparison of the speed limit below (found by tests/test_rogue.c). */
        ssize_t got = MsgRead(ctp->rcvid, &m, sizeof m, 0);
        int bad = got < (ssize_t)offsetof(arm_put_chunk_t, actions) || m.len == 0 || m.len > ARM_CHUNK_MAX ||
                  got < (ssize_t)(offsetof(arm_put_chunk_t, actions) + (size_t)m.len * sizeof m.actions[0]);
        for (int k = 0; !bad && k < m.len; k++)
            for (int j = 0; j < ARM_DOF; j++)
                if (!isfinite(m.actions[k][j])) { bad = 1; break; }
        if (bad) {
            pthread_mutex_lock(&g.lock);
            g.chunks_malformed++;
            pthread_mutex_unlock(&g.lock);
            MsgError(ctp->rcvid, EINVAL);
            return 0;
        }
        arm_put_reply_t r = {0, 0};
        pthread_mutex_lock(&g.lock);
        r.tick = g.tick;
        if (g.link_up && m.episode == g.episode && g.mode < ARM_MODE_STOP && m.t0 <= g.tick &&
            (!g.chunk_valid || m.t0 > g.chunk_t0)) {
            if (g.ring_n == ENS_MAX) {
                memmove(&g.ring[0], &g.ring[1], (ENS_MAX - 1) * sizeof g.ring[0]);
                g.ring_n--;
            }
            g.ring[g.ring_n].t0 = m.t0;
            g.ring[g.ring_n].len = m.len;
            memcpy(g.ring[g.ring_n].a, m.actions, (size_t)m.len * sizeof m.actions[0]);
            g.ring_n++;
            g.chunk_t0 = m.t0;
            g.chunk_len = m.len;
            g.chunk_infer_ms = m.infer_ms;
            g.chunk_latency = g.tick - m.t0;
            g.chunk_arrived = g.tick;
            g.latency_sum += g.chunk_latency;
            g.chunk_valid = 1;
            g.chunks_ok++;
            if (g.producer && ctp->info.pid != g.producer) g.producer_switches++;
            g.producer = ctp->info.pid;
            r.accepted = 1;
        } else {
            g.chunks_refused++;
        }
        pthread_mutex_unlock(&g.lock);
        MsgReply(ctp->rcvid, EOK, &r, sizeof r);
        return 0;
    }
    MsgError(ctp->rcvid, ENOSYS);
    return 0;
}

/* ---------------- /dev/robot/arm0: status (read) and commands (write) ---------------- */

static int format_status(char* b_, size_t n) {
    pthread_mutex_lock(&g.lock);
    int w = snprintf(b_, n,
        "lerobot-qnx armd   episode %u   tick %u (%.2f s)   mode %s\n"
        "policy : chunks accepted %u, refused %u, malformed %u; latency %u ticks (avg %.1f); "
        "chunk age %u/%u; ensemble %d; producer pid %d (switches %u)\n"
        "safety : held %u ticks; rate-clamped %u joint steps; robot-link timeouts %u; loop overruns %u\n"
        "task   : reward %d (best %d) %s\n"
        "rt     : memory locked %s; timer-pulse watchdog timeouts %u\n"
        "%s%s%s",
        g.episode, g.tick, g.tick / (double)ARM_HZ, g.link_up ? mode_name(g.mode) : "NO-LINK",
        g.chunks_ok, g.chunks_refused, g.chunks_malformed, g.chunk_latency, g.chunks_ok ? (double)g.latency_sum / g.chunks_ok : 0.0,
        g.chunk_valid ? g.tick - g.chunk_t0 : 0, g.chunk_valid ? g.chunk_len : 0, g.ens_used,
        (int)g.producer, g.producer_switches,
        g.holds, g.clamps, g.link_timeouts, g.overruns, g.reward, g.max_reward,
        g.max_reward >= 4 ? "SUCCESS" : "", g.mem_locked ? "yes" : "NO", g.pulse_timeouts,
        g.fault_active ? "fault  : " : "", g.fault_active ? g.fault_msg : "", g.fault_active ? "\n" : "");
    for (int b = 0; b < cfg.nbus && w < (int)n; b++)
        w += snprintf(b_ + w, n - (size_t)w,
                      "bus    : %-5s %s  servos answering %u/7; crc errors %u, timeouts %u, bad packets %u\n",
                      ARM_NAME[b], cfg.bus_spec[b], g.busst[b].answered, g.busst[b].crc_errors, g.busst[b].timeouts,
                      g.busst[b].bad);
    if (cfg.nbus && w < (int)n)
        w += snprintf(b_ + w, n - (size_t)w, "bus    : servo replies missed %u; faults %u\n", g.servo_misses,
                      g.bus_faults);
    if (w < (int)n) w += snprintf(b_ + w, n - (size_t)w, "qpos   :");
    for (int j = 0; j < ARM_DOF && w < (int)n; j++) w += snprintf(b_ + w, n - (size_t)w, " %.3f", g.qpos[j]);
    if (w < (int)n) w += snprintf(b_ + w, n - (size_t)w, "\n");
    pthread_mutex_unlock(&g.lock);
    return w < (int)n ? w : (int)n - 1;
}

static int io_read(resmgr_context_t* ctp, io_read_t* msg, iofunc_ocb_t* ocb) {
    int st = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    char buf[2048];
    int len = format_status(buf, sizeof buf);
    int off = (int)ocb->offset;
    int nb = off >= len ? 0 : len - off;
    if (nb > (int)_IO_READ_GET_NBYTES(msg)) nb = (int)_IO_READ_GET_NBYTES(msg);
    ocb->offset += nb;
    MsgReply(ctp->rcvid, nb, buf + off, (size_t)nb);
    return _RESMGR_NOREPLY;
}

static int io_write(resmgr_context_t* ctp, io_write_t* msg, iofunc_ocb_t* ocb) {
    int st = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    size_t nbytes = _IO_WRITE_GET_NBYTES(msg);
    char cmd[128];
    size_t m = nbytes < sizeof cmd - 1 ? nbytes : sizeof cmd - 1;
    if (resmgr_msgget(ctp, cmd, m, sizeof msg->i) < 0) return errno;
    cmd[m] = 0;
    int seed;
    pthread_mutex_lock(&g.lock);
    if (sscanf(cmd, "reset %d", &seed) == 1) { g.reset_seed = seed; g.reset_pending = 1; }
    else if (strncmp(cmd, "reset", 5) == 0) { g.reset_seed = 0; g.reset_pending = 1; }
    else if (strncmp(cmd, "stop", 4) == 0) { g.mode = ARM_MODE_STOP; g.chunk_valid = 0; }
    else if (strncmp(cmd, "run", 3) == 0) {
        if (g.fault_active) g.clear_fault = 1; /* the control thread reboots faulted servos, then WAIT */
        else if (g.mode == ARM_MODE_STOP) g.mode = ARM_MODE_WAIT;
    }
    else { pthread_mutex_unlock(&g.lock); return EINVAL; }
    pthread_mutex_unlock(&g.lock);
    logf_("command: %.*s", (int)strcspn(cmd, "\n"), cmd);
    _IO_SET_WRITE_NBYTES(ctp, (ssize_t)nbytes);
    return EOK;
}

int main(int argc, char** argv) {
    int opt;
    for (int j = 0; j < ARM_DOF; j++) cfg.max_step[j] = SERVO_STEP[j % 7];
    int uniform = 0;
    while ((opt = getopt(argc, argv, "s:p:B:P:m:r:k:n:Ed")) != -1) {
        switch (opt) {
        case 's': cfg.sim_ip = optarg; break;
        case 'p': cfg.port = atoi(optarg); break;
        case 'B': {
            const char* comma = strchr(optarg, ',');
            if (!comma) { fprintf(stderr, "armd: -B needs two buses: left,right\n"); return 2; }
            snprintf(cfg.bus_spec[0], sizeof cfg.bus_spec[0], "%.*s", (int)(comma - optarg), optarg);
            snprintf(cfg.bus_spec[1], sizeof cfg.bus_spec[1], "%s", comma + 1);
            cfg.nbus = 2;
            break;
        }
        case 'P': cfg.prio = atoi(optarg); break;
        case 'm':
            uniform = 1;
            for (int j = 0; j < ARM_DOF; j++) cfg.max_step[j] = (float)atof(optarg);
            break;
        case 'r': cfg.ramp = atoi(optarg); break;
        case 'k': cfg.ens_k = (float)atof(optarg); break;
        case 'n': cfg.path = optarg; break;
        case 'E': cfg.ensemble = 0; break;
        case 'd': cfg.debug = 1; break;
        default:
            fprintf(stderr, "usage: armd [-s sim_ip] [-p port] [-B left_bus,right_bus] [-P prio] [-m max_step_rad] "
                            "[-r ramp_ticks] [-k ens_k] [-n path] [-E] [-d]\n");
            return 2;
        }
    }
    /* lock every page now and in future (control thread stack, chunk ring): no page fault inside a tick */
    g.mem_locked = mlockall(MCL_CURRENT | MCL_FUTURE) == 0;
    if (!g.mem_locked) logf_("mlockall: %s", strerror(errno));
    if (link_open() != 0) { logf_("robot link to %s:%d failed: %s", cfg.sim_ip, cfg.port, strerror(errno)); return 1; }
    if (cfg.nbus && bus_setup() != 0) return 1;

    dispatch_t* dpp = dispatch_create();
    resmgr_attr_t rattr;
    memset(&rattr, 0, sizeof rattr);
    rattr.nparts_max = 1;
    rattr.msg_max_size = sizeof(arm_put_chunk_t) + 64;
    static resmgr_connect_funcs_t connect_funcs;
    static resmgr_io_funcs_t io_funcs;
    static iofunc_attr_t attr;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    io_funcs.write = io_write;
    /* 0644, owner root: anyone may read the status page and send policy messages, only the operator (root) may
     * write commands. With 0666 (until Dec 14) the policy process could have written "run" after a FAULT. */
    iofunc_attr_init(&attr, S_IFCHR | 0644, NULL, NULL);
    if (resmgr_attach(dpp, &rattr, cfg.path, _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &attr) < 0) {
        logf_("resmgr_attach %s: %s", cfg.path, strerror(errno));
        return 1;
    }
    if (message_attach(dpp, NULL, ARM_GET_OBS, ARM_PUT_CHUNK, policy_msg, NULL) < 0) {
        logf_("message_attach: %s", strerror(errno));
        return 1;
    }

    pthread_attr_t ta;
    pthread_attr_init(&ta);
    pthread_attr_setinheritsched(&ta, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&ta, SCHED_FIFO);
    struct sched_param sp = {.sched_priority = cfg.prio};
    pthread_attr_setschedparam(&ta, &sp);
    pthread_t th;
    if (pthread_create(&th, &ta, control_thread, NULL) != 0) { logf_("control thread: %s", strerror(errno)); return 1; }
    pthread_setname_np(th, "arm-50hz");

    char lim[64];
    if (uniform) snprintf(lim, sizeof lim, "max step %.3f rad/tick", cfg.max_step[0]);
    else snprintf(lim, sizeof lim, "servo speed limits %.3f/%.3f rad/tick", SERVO_STEP[0], SERVO_STEP[5]);
    logf_("serving %s (robot link %s:%d, %s, takeover ramp %d ticks, %s)", cfg.path, cfg.sim_ip, cfg.port, lim,
          cfg.ramp, cfg.ensemble ? "temporal ensembling" : "newest chunk only");
    dispatch_context_t* ctp = dispatch_context_alloc(dpp);
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) { logf_("dispatch_block: %s", strerror(errno)); return 1; }
        dispatch_handler(ctp);
    }
}
