/* lerobot-qnx: shared protocol between armd (50 Hz arm controller + /dev/robot/arm0 resource manager),
 * policyd (learned policy, ONNX Runtime) and the robot link (a MuJoCo simulation on the host, over UDP).
 *
 *  policyd --open("/dev/robot/arm0") + MsgSend(ARM_GET_OBS / ARM_PUT_CHUNK)--> armd --UDP 50 Hz--> robot (sim)
 *  policyd --open("/dev/robot/cam0") + MsgSend(CAM_GET_FRAME) ----------------> camd --TCP--> camera (sim)
 *  shell   --cat / echo  /dev/robot/arm0 ------------------------------------> armd
 */
#ifndef LEROBOT_QNX_H
#define LEROBOT_QNX_H

#include <stdint.h>
#include <sys/iomsg.h>

#define ARM_PATH        "/dev/robot/arm0"
#define ARM_DOF         14          /* ALOHA: 2 arms x (6 joints + 1 gripper) */
#define ARM_CHUNK_MAX   100         /* ACT action chunk length */
#define ARM_HZ          50
#define ARM_PERIOD_NS   (1000000000L / ARM_HZ)

/* ---- private messages to armd (message_attach range above the resource-manager I/O messages) ---- */
#define ARM_MSG_BASE    (_IO_MAX + 0x100)
enum { ARM_GET_OBS = ARM_MSG_BASE, ARM_PUT_CHUNK };

typedef struct {
    uint16_t type;      /* ARM_GET_OBS */
    uint16_t zero;
} arm_get_obs_t;

typedef struct {
    uint32_t episode;   /* increments on every reset; chunks from an old episode are refused */
    uint32_t tick;      /* control tick the joint positions belong to */
    uint32_t mode;      /* arm_mode_t */
    uint32_t chunk_age; /* ticks since the newest chunk's observation (ARM_AGE_NONE if there is none) */
    int32_t  producer;  /* pid of the process whose chunk is newest (0 = none yet): hot-standby arbitration */
    uint32_t quiet;     /* ticks since the newest chunk ARRIVED (ARM_AGE_NONE if there is none): the standby's cue */
    float    qpos[ARM_DOF];
} arm_obs_t;

#define ARM_AGE_NONE 0xffffffffu

typedef struct {
    uint16_t type;      /* ARM_PUT_CHUNK */
    uint16_t len;       /* actions in this chunk (<= ARM_CHUNK_MAX) */
    uint32_t episode;   /* from the arm_obs_t the policy used */
    uint32_t t0;        /* tick of the observation the chunk was computed from: action k is meant for tick t0+k */
    uint32_t infer_ms;  /* how long the policy took (for the status page) */
    float    actions[ARM_CHUNK_MAX][ARM_DOF];
} arm_put_chunk_t;

typedef struct {
    int32_t  accepted;  /* 1 = in use from now on, 0 = refused (stale episode or older than the active chunk) */
    uint32_t tick;      /* armd's tick when the chunk arrived; tick - t0 = the policy's real latency in ticks */
} arm_put_reply_t;

typedef enum {
    ARM_MODE_WAIT = 0,  /* after reset: holding the start pose until the first chunk arrives */
    ARM_MODE_RUN  = 1,  /* following the policy's chunk */
    ARM_MODE_HOLD = 2,  /* chunk ran out (policy late or dead): holding the last target */
    ARM_MODE_STOP = 3,  /* operator stop: holding, chunks refused until "run" */
    ARM_MODE_FAULT = 4, /* servo bus lost or a servo raised a hardware error: holding, chunks refused until "run" */
} arm_mode_t;

/* ---- camera frames from camd (src/camd.c), the only other server the policy may talk to ---- */
#define CAM_PATH        "/dev/robot/cam0"
#define CAM_MAGIC       0x434d4147u /* "GAMC" */
#define CAM_H           480
#define CAM_W           640
enum { CAM_GET_FRAME = ARM_MSG_BASE + 0x10 };

typedef struct {
    uint16_t type;      /* CAM_GET_FRAME */
    uint16_t zero;
} cam_get_frame_t;

typedef struct {
    uint32_t magic, tick, h, w;     /* followed by h*w*3 bytes, RGB */
} cam_frame_hdr_t;

/* ---- robot link: UDP, little-endian, 4-byte fields only (no padding) ---- */
#define SIM_MAGIC       0x4c524f42u /* "BORL" */
#define SIM_CMD_STEP    0u          /* arg = pid of the policy process whose chunk is newest (telemetry) */
#define SIM_CMD_RESET   1u          /* arg = seed */

typedef struct {
    uint32_t magic, tick, cmd, arg;
    uint32_t mode, chunk_age, holds, episode;   /* telemetry for the host's log and overlay */
    float    target[ARM_DOF];
} sim_cmd_t;

typedef struct {
    uint32_t magic, tick;
    int32_t  reward;     /* TransferCube: 4 = success */
    uint32_t flags;
    float    qpos[ARM_DOF];
} sim_state_t;

#endif
