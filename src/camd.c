/* camd: the camera driver of lerobot-qnx.
 *
 * A small resource manager that owns the camera link (TCP to the robot side) and serves frames at /dev/robot/cam0
 * over QNX message passing. It exists so that the learned process needs no network at all: policyd asks camd for a
 * frame and armd for the joint positions, both by MsgSend, and the security policy then gives policyd's type a
 * channel to exactly those two servers. Before camd, policyd opened the camera socket itself, so its type would have
 * needed the network stack, and with it a route to the servo buses (TCP in the simulation).
 *
 * - CAM_GET_FRAME (private message): fetch a fresh frame from the camera and reply with a header and the pixels.
 * - `cat /dev/robot/cam0`: a status line.
 * - -U uid: after attaching its path, camd gives up root for good (setgid, setuid).
 *
 * usage: camd [-c cam_ip] [-C cam_port] [-n path] [-U uid]
 */
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct _iofunc_ocb;
#define RESMGR_OCB_T struct _iofunc_ocb
#define IOFUNC_OCB_T struct _iofunc_ocb
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/neutrino.h>
#include <sys/socket.h>
#include <sys/stat.h>

#include "lerobot_qnx.h"

static struct {
    const char *cam_ip, *path;
    int cam_port, uid;
} cfg = {"192.168.122.1", CAM_PATH, 7001, -1};

static int cam_fd = -1;
static cam_frame_hdr_t hdr;
static unsigned char frame[CAM_H * CAM_W * 3];
static uint32_t served, failed, reconnects, last_client;

static void logf_(const char* fmt, ...) {
    char line[256];
    int n = snprintf(line, sizeof line, "camd: ");
    va_list ap;
    va_start(ap, fmt);
    n += vsnprintf(line + n, sizeof line - (size_t)n - 1, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof line - 2) n = (int)sizeof line - 2;
    line[n++] = '\n';
    write(STDERR_FILENO, line, (size_t)n);
}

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

/* one request, one frame; a broken link is reopened once */
static int cam_grab(void) {
    for (int attempt = 0; attempt < 2; attempt++) {
        if (cam_fd < 0) {
            cam_fd = socket(AF_INET, SOCK_STREAM, 0);
            if (cam_fd < 0) return -1;
            struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons((uint16_t)cfg.cam_port)};
            inet_pton(AF_INET, cfg.cam_ip, &a.sin_addr);
            int one = 1;
            setsockopt(cam_fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            struct timeval tv = {.tv_sec = 1}; /* a camera that stops mid-frame must not hang the driver */
            setsockopt(cam_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
            if (connect(cam_fd, (struct sockaddr*)&a, sizeof a) < 0) { close(cam_fd); cam_fd = -1; return -1; }
            reconnects++;
        }
        uint32_t req = CAM_MAGIC;
        if (send(cam_fd, &req, sizeof req, 0) == (ssize_t)sizeof req && read_full(cam_fd, &hdr, sizeof hdr) == 0 &&
            hdr.magic == CAM_MAGIC && hdr.h == CAM_H && hdr.w == CAM_W && read_full(cam_fd, frame, sizeof frame) == 0)
            return 0;
        close(cam_fd);
        cam_fd = -1;
    }
    return -1;
}

static int frame_msg(message_context_t* ctp, int code, unsigned flags, void* handle) {
    (void)code;
    (void)flags;
    (void)handle;
    last_client = (uint32_t)ctp->info.pid;
    if (cam_grab() != 0) {
        failed++;
        MsgError(ctp->rcvid, EIO);
        return 0;
    }
    served++;
    iov_t iov[2];
    SETIOV(&iov[0], &hdr, sizeof hdr);
    SETIOV(&iov[1], frame, sizeof frame);
    MsgReplyv(ctp->rcvid, EOK, iov, 2);
    return 0;
}

static int io_read(resmgr_context_t* ctp, io_read_t* msg, iofunc_ocb_t* ocb) {
    int st = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    char buf[256];
    int len = snprintf(buf, sizeof buf,
                       "lerobot-qnx camd   camera %s:%d %s   frames served %u, failed %u; link opened %u times; "
                       "last frame tick %u; last client pid %u; uid %d\n",
                       cfg.cam_ip, cfg.cam_port, cam_fd >= 0 ? "connected" : "not connected", served, failed,
                       reconnects, hdr.tick, last_client, (int)getuid());
    int off = (int)ocb->offset;
    int nb = off >= len ? 0 : len - off;
    if (nb > (int)_IO_READ_GET_NBYTES(msg)) nb = (int)_IO_READ_GET_NBYTES(msg);
    ocb->offset += nb;
    MsgReply(ctp->rcvid, nb, buf + off, (size_t)nb);
    return _RESMGR_NOREPLY;
}

int main(int argc, char** argv) {
    int opt;
    while ((opt = getopt(argc, argv, "c:C:n:U:")) != -1) {
        switch (opt) {
        case 'c': cfg.cam_ip = optarg; break;
        case 'C': cfg.cam_port = atoi(optarg); break;
        case 'n': cfg.path = optarg; break;
        case 'U': cfg.uid = atoi(optarg); break;
        default: fprintf(stderr, "usage: camd [-c cam_ip] [-C cam_port] [-n path] [-U uid]\n"); return 2;
        }
    }
    dispatch_t* dpp = dispatch_create();
    resmgr_attr_t rattr;
    memset(&rattr, 0, sizeof rattr);
    rattr.nparts_max = 2;
    rattr.msg_max_size = 2048;
    static resmgr_connect_funcs_t connect_funcs;
    static resmgr_io_funcs_t io_funcs;
    static iofunc_attr_t attr;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    iofunc_attr_init(&attr, S_IFCHR | 0444, NULL, NULL);
    if (dpp == NULL || resmgr_attach(dpp, &rattr, cfg.path, _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &attr) < 0) {
        logf_("resmgr_attach %s: %s", cfg.path, strerror(errno));
        return 1;
    }
    if (message_attach(dpp, NULL, CAM_GET_FRAME, CAM_GET_FRAME, frame_msg, NULL) < 0) {
        logf_("message_attach: %s", strerror(errno));
        return 1;
    }
    /* the path is attached: nothing camd does from here on needs root */
    if (cfg.uid > 0 && (setgid((gid_t)cfg.uid) != 0 || setuid((uid_t)cfg.uid) != 0)) {
        logf_("dropping root to uid %d: %s", cfg.uid, strerror(errno));
        return 1;
    }
    logf_("serving %s (camera %s:%d, uid %d)", cfg.path, cfg.cam_ip, cfg.cam_port, (int)getuid());
    dispatch_context_t* ctp = dispatch_context_alloc(dpp);
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) { logf_("dispatch_block: %s", strerror(errno)); return 1; }
        dispatch_handler(ctp);
    }
}
