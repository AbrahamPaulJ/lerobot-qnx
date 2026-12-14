/* policyd: the learned half of lerobot-qnx.
 *
 * Loop forever: ask armd for the current observation (ARM_GET_OBS over QNX message passing on /dev/robot/arm0),
 * ask camd for a camera frame (CAM_GET_FRAME on /dev/robot/cam0), run the exported LeRobot policy (ONNX Runtime C API), and hand the 100-step action chunk
 * back to armd (ARM_PUT_CHUNK) tagged with the observation's tick. armd decides which action of the chunk to use
 * at each 20 ms tick, so policyd may be slow, may stall, may crash: the arm holds and the task resumes when a new
 * chunk arrives. Runs at normal priority, below armd's control loop. It has no network and, once the model is loaded,
 * no file system: it switches to the security type policyd_t__run (two channels: armd, camd), then denies and locks
 * the process-manager abilities it does not need (spawn, fork, setuid, executable mappings, I/O, physical memory and
 * more: lq_secure.h). Every message to armd and camd has a kernel timeout (TimerTimeout).
 *
 * Plain C on purpose: ONNX Runtime from QNX's apk repo carries its own libc++; a C caller avoids mixing two C++
 * runtimes in one process.
 *
 * usage: policyd -m act.onnx [-t threads] [-P prio] [-S extra_ms] [-n max_chunks] [-T takeover_ticks] [-O]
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

#include <sys/neutrino.h>

#include <onnxruntime_c_api.h>

#include "lerobot_qnx.h"
#include "lq_secure.h"

#define IMG_H CAM_H
#define IMG_W CAM_W
#define ARM_TIMEOUT_NS 250000000ull  /* armd answers at once; no answer in 250 ms means it is stuck */
#define CAM_TIMEOUT_NS 2000000000ull /* camd fetches a frame from the camera first */

static const OrtApi* ort;
static struct {
    const char* model;
    int threads, prio, extra_ms, max_chunks, optimize_only, takeover;
} cfg = {NULL, 2, 10, 0, 0, 0, 40};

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

/* ---------------- camera (frames from camd over message passing; policyd has no network) ---------------- */

static int cam_fd = -1;
static struct {
    cam_frame_hdr_t h;
    unsigned char px[IMG_H * IMG_W * 3];
} cam;
#define frame cam.px

static int cam_grab(uint32_t* tick) {
    for (int attempt = 0; attempt < 2; attempt++) {
        if (cam_fd < 0 && (cam_fd = open(CAM_PATH, O_RDONLY)) < 0) return -1;
        cam_get_frame_t q = {.type = CAM_GET_FRAME};
        if (lq_msgsend(cam_fd, &q, sizeof q, &cam, sizeof cam, CAM_TIMEOUT_NS) == 0 && cam.h.magic == CAM_MAGIC &&
            cam.h.h == IMG_H && cam.h.w == IMG_W) {
            *tick = cam.h.tick;
            return 0;
        }
        if (errno == EIO) return -1; /* camd is there, the camera is not */
        close(cam_fd);               /* camd restarted: open its path again */
        cam_fd = -1;
    }
    return -1;
}

/* ---------------- main loop ---------------- */

int main(int argc, char** argv) {
    int opt;
    while ((opt = getopt(argc, argv, "m:t:P:S:n:OT:")) != -1) {
        switch (opt) {
        case 'm': cfg.model = optarg; break;
        case 't': cfg.threads = atoi(optarg); break;
        case 'P': cfg.prio = atoi(optarg); break;
        case 'S': cfg.extra_ms = atoi(optarg); break;
        case 'n': cfg.max_chunks = atoi(optarg); break;
        case 'O': cfg.optimize_only = 1; break;
        case 'T': cfg.takeover = atoi(optarg); break;
        default:
            fprintf(stderr, "usage: policyd -m act.onnx [-t threads] [-P prio] [-S extra_ms] [-n max_chunks] [-T ticks] "
                            "[-O]\n");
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
    /* One inference on zeros before the door closes: whatever the runtime allocates, maps or opens on its first
     * run, it does now, while the process may still read files. */
    OrtValue* warm = NULL;
    CHECK(ort->Run(session, NULL, in_names, (const OrtValue* const*)inputs, 2, out_names, 1, &warm));
    ort->ReleaseValue(warm);

    /* From here on the process only computes and talks to armd and camd. Two layers say so (lq_secure.h):
     * the security policy's run type (kernel-enforced, cannot be undone), then the ability lock. */
    if (lq_enter_run_type() == 0) fprintf(stderr, "policyd: security type policyd_t__run (channels: armd, camd)\n");
    else fprintf(stderr, "policyd: no type change: %s\n", errno == ENOTSUP ? "no security policy on this image" : strerror(errno));
    if (lq_lock_abilities() == 0)
        fprintf(stderr, "policyd: process-manager abilities locked (no spawn, fork, setuid, exec mappings, I/O)\n");
    else fprintf(stderr, "policyd: procmgr_ability lock failed: %s\n", strerror(errno));

    int arm = -1, was_active = -1;
    static arm_put_chunk_t put;
    for (int n = 0; cfg.max_chunks == 0 || n < cfg.max_chunks;) {
        if (arm < 0 && (arm = open(ARM_PATH, O_RDONLY)) < 0) { usleep(200000); continue; }

        arm_get_obs_t q = {.type = ARM_GET_OBS};
        arm_obs_t obs;
        if (lq_msgsend(arm, &q, sizeof q, &obs, sizeof obs, ARM_TIMEOUT_NS) < 0) {
            if (errno == ETIMEDOUT) fprintf(stderr, "policyd: armd did not answer within 250 ms\n");
            close(arm); arm = -1; continue;
        }
        if (obs.episode == 0 || obs.mode >= ARM_MODE_STOP) { usleep(100000); continue; } /* STOP or FAULT */

        /* Hot standby: several policyd may run. Only the producer of the newest chunk keeps computing; the others
         * wait, model loaded, and take over when no chunk has ARRIVED at armd for -T ticks (producer dead or
         * stuck). armd learns the producer from the kernel's message info, so no election protocol is needed.
         * Until Dec 14 the cue was the age of the newest chunk's observation (60 ticks). That age is about twice
         * the chunk delay even when all is well, so one slow inference woke the standby, two policies then shared
         * the CPUs, every chunk took twice as long, and both stayed active for good. Arrivals do not have that
         * trap: with two policies computing, chunks arrive more often, and the one that is not the producer
         * goes back to waiting. */
        int active = obs.producer == 0 || obs.producer == getpid() ||
                     (obs.quiet != ARM_AGE_NONE && obs.quiet >= (uint32_t)cfg.takeover);
        if (active != was_active) {
            fprintf(stderr, "policyd[%d]: %s (producer %d, last chunk arrived %u ticks ago)\n", getpid(),
                    active ? "ACTIVE" : "standby", obs.producer, obs.quiet);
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
