/* policyd: the learned half of lerobot-qnx.
 *
 * Loop forever: ask armd for the current observation (ARM_GET_OBS over QNX message passing on /dev/robot/arm0),
 * grab a camera frame, run the exported LeRobot policy (ONNX Runtime C API), and hand the 100-step action chunk
 * back to armd (ARM_PUT_CHUNK) tagged with the observation's tick. armd decides which action of the chunk to use
 * at each 20 ms tick, so policyd may be slow, may stall, may crash: the arm holds and the task resumes when a new
 * chunk arrives. Runs at normal priority, below armd's control loop. Once the model is loaded it denies and locks
 * the process-manager abilities it does not need (spawn, fork, setuid, executable mappings, I/O, physical memory and
 * more: lq_secure.h), and every message to armd has a kernel timeout (TimerTimeout).
 *
 * Plain C on purpose: ONNX Runtime from QNX's apk repo carries its own libc++; a C caller avoids mixing two C++
 * runtimes in one process.
 *
 * usage: policyd -m act.onnx [-c cam_ip] [-C cam_port] [-t threads] [-P prio] [-S extra_ms] [-n max_chunks] [-O]
 *   -O: optimise the model graph once and save it as <model>.opt (later starts load it, much faster)
 */
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/neutrino.h>
#include <sys/socket.h>

#include <onnxruntime_c_api.h>

#include "lerobot_qnx.h"
#include "lq_secure.h"

#define CAM_MAGIC 0x434d4147u /* "GAMC" */
#define IMG_H 480
#define IMG_W 640
#define ARM_TIMEOUT_NS 250000000ull /* armd answers at once; no answer in 250 ms means it is stuck */

typedef struct {
    uint32_t magic, tick, h, w;
} cam_hdr_t;

static const OrtApi* ort;
static struct {
    const char *model, *cam_ip;
    int cam_port, threads, prio, extra_ms, max_chunks, optimize_only, takeover;
} cfg = {NULL, "192.168.122.1", 7001, 2, 10, 0, 0, 0, 60};

#define CHECK(expr)                                                                                 \
    do {                                                                                            \
        OrtStatus* _s = (expr);                                                                     \
        if (_s) {                                                                                   \
            fprintf(stderr, "policyd: %s: %s\n", #expr, ort->GetErrorMessage(_s));                  \
            exit(1);                                                                                \
        }                                                                                           \
    } while (0)

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

/* ---------------- camera (TCP from the robot side) ---------------- */

static int cam_fd = -1;
static unsigned char frame[IMG_H * IMG_W * 3];

static int read_full(int fd, void* p, size_t n) {
    unsigned char* b = p;
    while (n) {
        ssize_t r = recv(fd, b, n, 0);
        if (r <= 0) return -1;
        b += r;
        n -= (size_t)r;
    }
    return 0;
}

static int cam_grab(uint32_t* tick) {
    for (int attempt = 0; attempt < 2; attempt++) {
        if (cam_fd < 0) {
            cam_fd = socket(AF_INET, SOCK_STREAM, 0);
            struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons((uint16_t)cfg.cam_port)};
            inet_pton(AF_INET, cfg.cam_ip, &a.sin_addr);
            int one = 1;
            setsockopt(cam_fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            if (connect(cam_fd, (struct sockaddr*)&a, sizeof a) < 0) { close(cam_fd); cam_fd = -1; return -1; }
        }
        uint32_t req = CAM_MAGIC;
        cam_hdr_t h;
        if (send(cam_fd, &req, sizeof req, 0) == (ssize_t)sizeof req && read_full(cam_fd, &h, sizeof h) == 0 &&
            h.magic == CAM_MAGIC && h.h == IMG_H && h.w == IMG_W && read_full(cam_fd, frame, sizeof frame) == 0) {
            *tick = h.tick;
            return 0;
        }
        close(cam_fd);
        cam_fd = -1;
    }
    return -1;
}

/* ---------------- main loop ---------------- */

int main(int argc, char** argv) {
    int opt;
    while ((opt = getopt(argc, argv, "m:c:C:t:P:S:n:OT:")) != -1) {
        switch (opt) {
        case 'm': cfg.model = optarg; break;
        case 'c': cfg.cam_ip = optarg; break;
        case 'C': cfg.cam_port = atoi(optarg); break;
        case 't': cfg.threads = atoi(optarg); break;
        case 'P': cfg.prio = atoi(optarg); break;
        case 'S': cfg.extra_ms = atoi(optarg); break;
        case 'n': cfg.max_chunks = atoi(optarg); break;
        case 'O': cfg.optimize_only = 1; break;
        case 'T': cfg.takeover = atoi(optarg); break;
        default:
            fprintf(stderr, "usage: policyd -m act.onnx [-c cam_ip] [-C cam_port] [-t threads] [-P prio] "
                            "[-S extra_ms] [-n max_chunks] [-O]\n");
            return 2;
        }
    }
    if (!cfg.model) { fprintf(stderr, "policyd: -m model.onnx is required\n"); return 2; }
    struct sched_param sp = {.sched_priority = cfg.prio};
    sched_setscheduler(0, SCHED_RR, &sp);

    ort = OrtGetApiBase()->GetApi(ORT_API_VERSION);
    OrtEnv* env;
    CHECK(ort->CreateEnv(ORT_LOGGING_LEVEL_ERROR, "policyd", &env));
    OrtSessionOptions* so;
    CHECK(ort->CreateSessionOptions(&so));
    CHECK(ort->SetIntraOpNumThreads(so, cfg.threads));
    /* A restart after a crash should be quick: graph optimisation of the 138 MB model takes seconds, so it is done
     * once (-O writes <model>.opt) and later starts load the optimised graph with optimisation switched off. */
    char opt_path[512];
    snprintf(opt_path, sizeof opt_path, "%s.opt", cfg.model);
    const char* load_path = cfg.model;
    if (cfg.optimize_only) {
        CHECK(ort->SetSessionGraphOptimizationLevel(so, ORT_ENABLE_EXTENDED));
        CHECK(ort->SetOptimizedModelFilePath(so, opt_path));
    } else if (access(opt_path, R_OK) == 0) {
        CHECK(ort->SetSessionGraphOptimizationLevel(so, ORT_DISABLE_ALL));
        load_path = opt_path;
    } else {
        CHECK(ort->SetSessionGraphOptimizationLevel(so, ORT_ENABLE_EXTENDED));
    }
    OrtSession* session;
    double t = now_ms();
    CHECK(ort->CreateSession(env, load_path, so, &session));
    fprintf(stderr, "policyd: model %s loaded in %.0f ms (%d threads, priority %d)\n", load_path, now_ms() - t,
            cfg.threads, cfg.prio);
    if (cfg.optimize_only) { fprintf(stderr, "policyd: wrote %s\n", opt_path); return 0; }

    /* From here on the process only computes and talks: deny and lock what it does not need (lq_secure.h). */
    if (lq_lock_abilities() == 0)
        fprintf(stderr, "policyd: process-manager abilities locked (no spawn, fork, setuid, exec mappings, I/O)\n");
    else fprintf(stderr, "policyd: procmgr_ability lock failed: %s\n", strerror(errno));

    OrtMemoryInfo* mem;
    CHECK(ort->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &mem));
    static float image[3 * IMG_H * IMG_W];
    static float state[ARM_DOF];
    const int64_t img_shape[] = {1, 3, IMG_H, IMG_W}, st_shape[] = {1, ARM_DOF};
    OrtValue* inputs[2];
    CHECK(ort->CreateTensorWithDataAsOrtValue(mem, image, sizeof image, img_shape, 4,
                                              ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &inputs[0]));
    CHECK(ort->CreateTensorWithDataAsOrtValue(mem, state, sizeof state, st_shape, 2,
                                              ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &inputs[1]));
    const char* in_names[] = {"image", "state"};
    const char* out_names[] = {"actions"};

    int arm = -1, was_active = -1;
    static arm_put_chunk_t put;
    for (int n = 0; cfg.max_chunks == 0 || n < cfg.max_chunks;) {
        if (arm < 0 && (arm = open(ARM_PATH, O_RDWR)) < 0) { usleep(200000); continue; }

        arm_get_obs_t q = {.type = ARM_GET_OBS};
        arm_obs_t obs;
        if (lq_msgsend(arm, &q, sizeof q, &obs, sizeof obs, ARM_TIMEOUT_NS) < 0) {
            if (errno == ETIMEDOUT) fprintf(stderr, "policyd: armd did not answer within 250 ms\n");
            close(arm); arm = -1; continue;
        }
        if (obs.episode == 0 || obs.mode >= ARM_MODE_STOP) { usleep(100000); continue; } /* STOP or FAULT */

        /* Hot standby: several policyd may run. Only the producer of the newest chunk keeps computing; the others
         * wait, model loaded, and take over when the newest chunk gets older than -T ticks (producer dead or
         * stuck). armd learns the producer from the kernel's message info, so no election protocol is needed. */
        int active = obs.producer == 0 || obs.producer == getpid() ||
                     (obs.chunk_age != ARM_AGE_NONE && obs.chunk_age >= (uint32_t)cfg.takeover);
        if (active != was_active) {
            fprintf(stderr, "policyd[%d]: %s (producer %d, chunk age %u)\n", getpid(),
                    active ? "ACTIVE" : "standby", obs.producer, obs.chunk_age);
            was_active = active;
        }
        if (!active) { usleep(20000); continue; }

        uint32_t cam_tick;
        if (cam_grab(&cam_tick) != 0) { fprintf(stderr, "policyd: camera unavailable\n"); usleep(200000); continue; }

        double t0 = now_ms();
        for (int c = 0; c < 3; c++)
            for (int i = 0; i < IMG_H * IMG_W; i++) image[c * IMG_H * IMG_W + i] = frame[i * 3 + c] * (1.0f / 255.0f);
        memcpy(state, obs.qpos, sizeof state);
        OrtValue* out = NULL;
        CHECK(ort->Run(session, NULL, in_names, (const OrtValue* const*)inputs, 2, out_names, 1, &out));
        float* actions;
        CHECK(ort->GetTensorMutableData(out, (void**)&actions));
        if (cfg.extra_ms > 0) usleep((useconds_t)cfg.extra_ms * 1000); /* fault injection: a slower model */

        put.type = ARM_PUT_CHUNK;
        put.len = ARM_CHUNK_MAX;
        put.episode = obs.episode;
        put.t0 = obs.tick;
        put.infer_ms = (uint32_t)(now_ms() - t0);
        memcpy(put.actions, actions, sizeof put.actions);
        ort->ReleaseValue(out);

        arm_put_reply_t r;
        if (lq_msgsend(arm, &put, sizeof put, &r, sizeof r, ARM_TIMEOUT_NS) < 0) {
            if (errno == ETIMEDOUT) fprintf(stderr, "policyd: armd did not answer within 250 ms\n");
            close(arm); arm = -1; continue;
        }
        n++;
        fprintf(stderr, "policyd: chunk t0=%u (camera tick %u) %s, arrived %u ticks later (%u ms compute)\n",
                obs.tick, cam_tick, r.accepted ? "accepted" : "refused", r.tick - obs.tick, put.infer_ms);
    }
    return 0;
}
