/* On-target tests for armd. Runs on QNX next to a test instance of armd:
 *   armd -n /dev/robot/test0 -s 127.0.0.1 -p 7100 &   then   test_armd /dev/robot/test0 7100
 * The test plays the robot (UDP on localhost: every command is answered with joint positions = the commanded targets)
 * and the policy (private messages on the resource manager path), and checks what armd commands at every tick.
 */
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/neutrino.h>
#include <sys/socket.h>

#include "lerobot_qnx.h"

#define MAXT 20000
static float targets[MAXT][ARM_DOF];
static uint32_t modes[MAXT];
static atomic_uint robot_tick;  /* ticks the fake robot has executed in this episode */
static atomic_int resets;
static float start_pose[ARM_DOF];
static int fails, passes;

#define CHECK(cond, ...)                                                                \
    do {                                                                                \
        if (cond) { passes++; }                                                         \
        else { fails++; printf("  FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } \
    } while (0)

static void* robot(void* arg) {
    int port = *(int*)arg;
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port)};
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(s, (struct sockaddr*)&a, sizeof a) < 0) { perror("bind"); exit(2); }
    for (;;) {
        sim_cmd_t c;
        struct sockaddr_in from;
        socklen_t fl = sizeof from;
        if (recvfrom(s, &c, sizeof c, 0, (struct sockaddr*)&from, &fl) != (ssize_t)sizeof c || c.magic != SIM_MAGIC)
            continue;
        sim_state_t st = {.magic = SIM_MAGIC};
        if (c.cmd == SIM_CMD_RESET) {
            atomic_store(&robot_tick, 0);
            atomic_fetch_add(&resets, 1);
            memcpy(st.qpos, start_pose, sizeof st.qpos);
            st.tick = 0;
        } else {
            if (c.tick < MAXT) { memcpy(targets[c.tick], c.target, sizeof c.target); modes[c.tick] = c.mode; }
            memcpy(st.qpos, c.target, sizeof st.qpos);  /* perfect tracking */
            st.tick = c.tick + 1;
            atomic_store(&robot_tick, c.tick + 1);
        }
        sendto(s, &st, sizeof st, 0, (struct sockaddr*)&from, fl);
    }
    return NULL;
}

static void wait_tick(uint32_t t) {
    while (atomic_load(&robot_tick) < t) usleep(2000);
}

static int arm;
static arm_obs_t obs(void) {
    arm_get_obs_t q = {.type = ARM_GET_OBS};
    arm_obs_t o;
    if (MsgSend(arm, &q, sizeof q, &o, sizeof o) < 0) { perror("MsgSend GET_OBS"); exit(2); }
    return o;
}
static arm_put_chunk_t chunk;
static arm_put_reply_t put(uint32_t episode, uint32_t t0, uint16_t len) {
    chunk.type = ARM_PUT_CHUNK;
    chunk.episode = episode;
    chunk.t0 = t0;
    chunk.len = len;
    arm_put_reply_t r;
    if (MsgSend(arm, &chunk, sizeof chunk, &r, sizeof r) < 0) { perror("MsgSend PUT_CHUNK"); exit(2); }
    return r;
}
static void fill_const(float delta) {
    for (int k = 0; k < ARM_CHUNK_MAX; k++)
        for (int j = 0; j < ARM_DOF; j++) chunk.actions[k][j] = start_pose[j] + delta;
}
static int command(const char* path, const char* cmd) {
    int fd = open(path, O_WRONLY);
    if (fd < 0) return -1;
    ssize_t n = write(fd, cmd, strlen(cmd));
    close(fd);
    return n == (ssize_t)strlen(cmd) ? 0 : -1;
}
static int read_status(const char* path, char* buf, size_t n) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t r = read(fd, buf, n - 1);
    close(fd);
    buf[r > 0 ? r : 0] = 0;
    return (int)r;
}
static int near(float a, float b) { return fabsf(a - b) < 1e-5f; }
/* armd's default per-joint speed limits (rad/tick) and takeover ramp: keep in step with SERVO_STEP in src/armd.c */
static const float LIMIT[7] = {0.063f, 0.063f, 0.063f, 0.063f, 0.063f, 0.096f, 0.25f};
#define RAMP 25

int main(int argc, char** argv) {
    if (argc != 3) { fprintf(stderr, "usage: %s /dev/robot/test0 port\n", argv[0]); return 2; }
    const char* path = argv[1];
    int port = atoi(argv[2]);
    for (int j = 0; j < ARM_DOF; j++) start_pose[j] = 0.1f * (float)j;
    pthread_t th;
    pthread_create(&th, NULL, robot, &port);
    for (int i = 0; i < 50 && (arm = open(path, O_RDWR)) < 0; i++) usleep(100000);
    if (arm < 0) { perror(path); return 2; }

    printf("1. reset: arm waits at the start pose until the first chunk\n");
    uint32_t ep0 = obs().episode;
    CHECK(command(path, "reset 5") == 0, "write reset");
    while (atomic_load(&resets) == 0) usleep(2000);
    wait_tick(10);
    arm_obs_t o = obs();
    CHECK(o.episode == ep0 + 1, "episode %u, expected %u", o.episode, ep0 + 1);
    CHECK(o.mode == ARM_MODE_WAIT, "mode %u, expected WAIT", o.mode);
    /* before any chunk, the first policy that asks is named to compute it (here: this test) */
    CHECK(o.producer == getpid() && o.chunk_age == ARM_AGE_NONE, "producer %d / chunk age %u before any chunk",
          o.producer, o.chunk_age);
    int ok = 1;
    for (int t = 0; t < 10; t++) for (int j = 0; j < ARM_DOF; j++) ok &= near(targets[t][j], start_pose[j]);
    CHECK(ok, "targets moved before any chunk");

    printf("2. latency alignment: action k of a chunk observed at tick t0 is commanded at tick t0+k (after the ramp)\n");
    o = obs();
    uint32_t t0 = o.tick;
    for (int k = 0; k < ARM_CHUNK_MAX; k++)
        for (int j = 0; j < ARM_DOF; j++) chunk.actions[k][j] = start_pose[j] + 0.001f * (float)k;
    usleep(150000); /* the policy "thinks" for 150 ms: the chunk arrives ~7 ticks late */
    arm_put_reply_t r = put(o.episode, t0, 50);
    CHECK(r.accepted == 1, "chunk refused");
    CHECK(r.tick > t0, "arrival tick %u not after t0 %u", r.tick, t0);
    o = obs();
    CHECK(o.producer == getpid(), "producer %d, expected our pid %d (from the kernel's message info)", o.producer,
          getpid());
    CHECK(o.chunk_age == o.tick - t0, "chunk age %u, expected %u", o.chunk_age, o.tick - t0);
    wait_tick(t0 + 49);
    ok = 1;
    int checked = 0;
    for (uint32_t s = r.tick + RAMP + 2; s < t0 + 49; s++, checked++)
        for (int j = 0; j < ARM_DOF; j++) ok &= near(targets[s][j], start_pose[j] + 0.001f * (float)(s - t0));
    CHECK(ok && checked >= 5, "targets not aligned to t0 (%d ticks checked from %u)", checked, r.tick + RAMP + 2);
    CHECK(modes[t0 + 44] == ARM_MODE_RUN, "mode %u at t0+44, expected RUN", modes[t0 + 44]);

    printf("3. chunk exhausted: the arm holds its last target\n");
    wait_tick(t0 + 60);
    ok = 1;
    for (uint32_t s = t0 + 50; s < t0 + 60; s++)
        for (int j = 0; j < ARM_DOF; j++) ok &= near(targets[s][j], start_pose[j] + 0.049f);
    CHECK(ok, "targets changed after the chunk ran out");
    CHECK(modes[t0 + 55] == ARM_MODE_HOLD, "mode %u, expected HOLD", modes[t0 + 55]);

    printf("4. refused chunks: wrong episode, not newer than the active one, from the future\n");
    o = obs();
    CHECK(put(o.episode + 7, o.tick, 10).accepted == 0, "chunk from another episode accepted");
    CHECK(put(o.episode, t0, 10).accepted == 0, "chunk not newer than the active one accepted");
    CHECK(put(o.episode, o.tick + 100, 10).accepted == 0, "chunk from the future accepted");

    printf("5. temporal ensembling: overlapping chunks are averaged with weights exp(-0.01 i), oldest first\n");
    o = obs();
    uint32_t t1 = o.tick;
    fill_const(0.05f);
    CHECK(put(o.episode, t1, 100).accepted == 1, "chunk A refused");
    wait_tick(t1 + 2);
    fill_const(0.06f);
    CHECK(put(o.episode, t1 + 1, 100).accepted == 1, "chunk B refused");
    wait_tick(t1 + 45);
    float w = expf(-0.01f), expect = (0.05f + 0.06f * w) / (1.0f + w);
    ok = 1;
    for (uint32_t s = t1 + RAMP + 5; s < t1 + 45; s++)
        for (int j = 0; j < ARM_DOF; j++) ok &= near(targets[s][j], start_pose[j] + expect);
    CHECK(ok, "ensemble target %f, expected %f", targets[t1 + 20][0] - start_pose[0], expect);

    printf("6. safety envelope: no joint target moves faster than its servo (0.063 / 0.096 rad per tick)\n");
    o = obs();
    fill_const(1.0f);
    CHECK(put(o.episode, o.tick, 100).accepted == 1, "chunk C refused");
    wait_tick(o.tick + 20);
    float over = 0;
    int clamped = 0, worst = -1;
    for (uint32_t s = o.tick; s < o.tick + 20; s++) /* the chunk can apply from tick o.tick itself */
        for (int j = 0; j < ARM_DOF; j++) {
            float d = fabsf(targets[s][j] - targets[s - 1][j]);
            if (d - LIMIT[j % 7] > over) { over = d - LIMIT[j % 7]; worst = j; }
            if (j == 0 && near(d, LIMIT[0])) clamped = 1;
        }
    CHECK(over <= 1e-5f, "joint %d moved %f rad past its limit in one tick", worst, over);
    CHECK(clamped, "the waist limit (0.063) never engaged on a 0.9 rad jump");
    if (!clamped)
        for (uint32_t s = o.tick - 2; s < o.tick + 8; s++)
            printf("    tick %u target[0] %+.5f step %+.5f mode %u\n", s, targets[s][0] - start_pose[0],
                   targets[s][0] - targets[s - 1][0], modes[s]);

    printf("7. operator stop: chunks refused, arm holds; run: back to WAIT\n");
    CHECK(command(path, "stop") == 0, "write stop");
    o = obs();
    wait_tick(o.tick + 3);
    CHECK(put(o.episode, o.tick, 10).accepted == 0, "chunk accepted while stopped");
    uint32_t ts = atomic_load(&robot_tick);
    wait_tick(ts + 10);
    ok = 1;
    for (uint32_t s = ts; s < ts + 9; s++)
        for (int j = 0; j < ARM_DOF; j++) ok &= near(targets[s][j], targets[ts - 1][j]);
    CHECK(ok, "arm moved while stopped");
    CHECK(command(path, "run") == 0, "write run");
    CHECK(obs().mode == ARM_MODE_WAIT, "mode after run %u, expected WAIT", obs().mode);
    CHECK(command(path, "dance") != 0, "unknown command accepted");

    printf("8. takeover ramp: a new policy blends in from the held pose over %d ticks, no jump\n", RAMP);
    int r0 = atomic_load(&resets);
    CHECK(command(path, "reset 6") == 0, "write reset");
    while (atomic_load(&resets) == r0) usleep(2000);
    wait_tick(5);
    o = obs();
    fill_const(0.02f); /* goal: start pose + 0.02 on every joint, far below every speed limit */
    CHECK(put(o.episode, o.tick, 100).accepted == 1, "chunk D refused");
    wait_tick(o.tick + RAMP + 15);
    uint32_t first = 0;
    for (uint32_t s = o.tick; s < o.tick + 10 && !first; s++) if (modes[s] == ARM_MODE_RUN) first = s;
    CHECK(first != 0, "policy never took over");
    if (first) {
        ok = 1;
        for (int i = 0; i < RAMP + 10; i++)
            for (int j = 0; j < ARM_DOF; j++) {
                float a = i + 1 < RAMP ? (float)(i + 1) / RAMP : 1.0f;
                ok &= fabsf(targets[first + i][j] - (start_pose[j] + 0.02f * a)) < 1e-5f;
            }
        CHECK(ok, "ramp: tick %u target %f, expected %f (first ramp tick), tick %u target %f, expected %f",
              first, targets[first][0] - start_pose[0], 0.02f / RAMP, first + RAMP, targets[first + RAMP][0] -
              start_pose[0], 0.02f);
    }

    printf("9. status page and loop health\n");
    char buf[2048];
    CHECK(read_status(path, buf, sizeof buf) > 0, "status read failed");
    CHECK(strstr(buf, "episode") && strstr(buf, "mode") && strstr(buf, "ensemble"), "status page fields missing");
    unsigned overruns = 999, timeouts = 999;
    char* p = strstr(buf, "loop overruns");
    if (p) sscanf(p, "loop overruns %u", &overruns);
    p = strstr(buf, "robot-link timeouts");
    if (p) sscanf(p, "robot-link timeouts %u", &timeouts);
    CHECK(overruns == 0, "loop overruns %u over %u ticks", overruns, atomic_load(&robot_tick));
    CHECK(timeouts == 0, "robot-link timeouts %u", timeouts);
    unsigned late = 999;
    p = strstr(buf, "timer-pulse watchdog timeouts");
    if (p) sscanf(p, "timer-pulse watchdog timeouts %u", &late);
    CHECK(strstr(buf, "memory locked yes") != NULL, "armd's memory is not locked (mlockall)");
    CHECK(late == 0, "timer-pulse watchdog fired %u times", late);

    printf("%d passed, %d failed (%u control ticks)\n", passes, fails, atomic_load(&robot_tick));
    return fails ? 1 : 0;
}
