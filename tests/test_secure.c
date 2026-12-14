/* On-target tests for lq_secure.h, the containment policyd puts itself in. Runs on QNX as root, next to the test
 * armd instance (same as test_armd):   test_secure /dev/robot/test0
 *
 * It becomes what policyd is (user 1000), locks its abilities with lq_lock_abilities(), then checks both sides:
 * what policyd needs still works (message passing to armd, re-opening armd's path, threads, memory, sockets), and
 * what it must not do is refused: spawning and mapping executable memory (each shown to work before the lock
 * first), and undoing the lock. Then lq_msgsend(): a server that never replies, and one that never receives, both
 * time out within the bound. It also prints what abilities do not cover: raising its own priority within the
 * non-root range, and signalling a process of the same user.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <secpol/secpol.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <sys/wait.h>
#include <netinet/in.h>
#include <sys/neutrino.h>
#include <sys/mman.h>
#include <sys/socket.h>

#include "lerobot_qnx.h"
#include "lq_secure.h"

static int fails, passes;
#define CHECK(cond, ...)                                                                                        \
    do {                                                                                                        \
        if (cond) { passes++; }                                                                                 \
        else { fails++; printf("  FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); }    \
    } while (0)

extern char** environ;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

/* a server that receives each message and never replies */
static int chid_noreply;
static void* noreply_server(void* a) {
    (void)a;
    char buf[64];
    for (;;) {
        struct _msg_info info;
        /* never MsgReply: the sender stays REPLY-blocked until its own timeout unblocks it. The channel has no
         * _NTO_CHF_UNBLOCK: with that flag the kernel would only notify this server, and the sender would wait
         * for a reply forever (which is how the first version of this test hung). */
        if (MsgReceive(chid_noreply, buf, sizeof buf, &info) == -1) break;
    }
    return NULL;
}

static void* worker(void* a) { (void)a; return (void*)42; }

static const char* self_path; /* this test itself: spawning it with --child returns at once */
static const char* spawn_target(void) { return access(self_path, X_OK) == 0 ? self_path : NULL; }

static int try_spawn(const char* path) {
    pid_t pid;
    char* argv[] = {(char*)path, "--child0", NULL};
    int rc = posix_spawn(&pid, path, NULL, NULL, argv, environ);
    if (rc == 0) {
        int st;
        waitpid(pid, &st, 0);
    }
    return rc;
}

int main(int argc, char** argv) {
    if (argc > 1 && strcmp(argv[1], "--child0") == 0) return 0;              /* spawned to test spawning */
    if (argc > 1 && strcmp(argv[1], "--child") == 0) { sleep(3); return 0; } /* the sibling process */
    self_path = argv[0];
    const char* path = argc > 1 ? argv[1] : "/dev/robot/test0";
    alarm(30); /* a test that hangs must fail, not stall the whole on-target run */
    const char* sp = spawn_target();

    /* set-up while still privileged: the never-replying server and a TCP listener (a stand-in for the camera) */
    chid_noreply = ChannelCreate(_NTO_CHF_PRIVATE);
    int coid_noreply = ConnectAttach(0, 0, chid_noreply, _NTO_SIDE_CHANNEL, 0);
    pthread_t srv;
    pthread_create(&srv, NULL, noreply_server, NULL);
    int chid_dead = ChannelCreate(_NTO_CHF_PRIVATE); /* nobody ever receives on this one */
    int coid_dead = ConnectAttach(0, 0, chid_dead, _NTO_SIDE_CHANNEL, 0);
    int lsock = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in la = {.sin_family = AF_INET, .sin_port = 0, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    bind(lsock, (struct sockaddr*)&la, sizeof la);
    listen(lsock, 1);
    socklen_t ll = sizeof la;
    getsockname(lsock, (struct sockaddr*)&la, &ll);

    printf("1. before locking (user 1000, like policyd under SLM)\n");
    CHECK(sp != NULL, "no executable found to test spawning with");
    CHECK(sp && try_spawn(sp) == 0, "spawn %s failed before locking: so the later check would prove nothing", sp);
    CHECK(setgid(1000) == 0 && setuid(1000) == 0, "setuid(1000): %s", strerror(errno));
    CHECK(getuid() == 1000 && geteuid() == 1000, "not user 1000");
    CHECK(sp && try_spawn(sp) == 0, "a normal user 1000 cannot spawn: the lock would prove nothing");
    /* this thread's priority, as policyd would raise its own: allowed to a normal user before the lock */
    struct sched_param prm = {.sched_priority = 60}, rr = {.sched_priority = 10}, now;
    int pol, prio_before = pthread_setschedparam(pthread_self(), SCHED_FIFO, &prm) == 0;
    int restored = pthread_setschedparam(pthread_self(), SCHED_RR, &rr) == 0 &&
                   pthread_getschedparam(pthread_self(), &pol, &now) == 0 && now.sched_priority == 10;
    CHECK(restored, "could not return to RR priority 10 after the check");
    /* On an image with a security policy this test runs under the operator shell's type (user_root_t), and the
     * type's abilities are what the kernel goes by: the self-lock below is then not what holds a process. There
     * the proof is tests/test_rogue.c, which runs under policyd's own type. The lock checks count only on an
     * image without a policy (the fallback layer). */
    const char* tn = secpol_get_type_name(NULL, secpol_type_id());
    int typed = access("/proc/boot/secpolpush", F_OK) == 0; /* the image carries a policy (as scripts/up-slm.sh tests) */
    if (!tn || !*tn) tn = "(name not readable)";
    const char* cap = argc > 2 ? argv[2] : NULL;
    pid_t sib;
    char* sargv[] = {argv[0], "--child", NULL};
    CHECK(posix_spawn(&sib, argv[0], NULL, NULL, sargv, environ) == 0, "spawn a sibling (user 1000)");
    void* x = mmap(NULL, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_ANON, NOFD, 0);
    CHECK(x != MAP_FAILED, "cannot map executable memory before the lock: the later check would prove nothing");
    if (x != MAP_FAILED) munmap(x, 4096);

    printf("2. lq_lock_abilities(): the listed process-manager abilities denied and locked\n");
    CHECK(lq_lock_abilities() == 0, "procmgr_ability lock: %s", strerror(errno));

    printf("3. still allowed: what policyd does after loading its model\n");
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0, "open %s read-only (armd, owned by root) after locking: %s", path, strerror(errno));
    int wfd = open(path, O_WRONLY); /* operator commands are written to this path: root only (0644) */
    CHECK(wfd < 0 && errno == EACCES, "user 1000 can open %s for writing: it could send operator commands", path);
    if (wfd >= 0) close(wfd);
    arm_get_obs_t q = {.type = ARM_GET_OBS};
    arm_obs_t obs;
    CHECK(fd >= 0 && lq_msgsend(fd, &q, sizeof q, &obs, sizeof obs, 250000000ull) == 0,
          "ARM_GET_OBS to armd: %s", strerror(errno));
    if (fd >= 0) close(fd);
    fd = open(path, O_RDONLY); /* armd restarted by SLM: policyd re-opens the path */
    CHECK(fd >= 0, "re-open %s: %s", path, strerror(errno));
    if (fd >= 0) close(fd);
    pthread_t th;
    void* ret = NULL;
    CHECK(pthread_create(&th, NULL, worker, NULL) == 0 && pthread_join(th, &ret) == 0 && ret == (void*)42,
          "thread creation (ONNX Runtime's intra-op threads)");
    size_t big = 256u << 20;
    char* m = malloc(big);
    if (m) memset(m, 1, big);
    CHECK(m != NULL, "malloc 256 MB (model-sized memory)");
    free(m);
    int cs = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(cs >= 0 && connect(cs, (struct sockaddr*)&la, sizeof la) == 0, "TCP connect (camera): %s",
          strerror(errno));
    close(cs);

    printf("4. refused after locking\n");
    int spawn1 = sp && try_spawn(sp) == 0;
    x = mmap(NULL, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_ANON, NOFD, 0);
    procmgr_ability(0, PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_SPAWN, PROCMGR_AID_EOL); /* try to undo */
    int spawn2 = sp && try_spawn(sp) == 0;
    if (typed) {
        printf("   note: security type %s: spawn after the lock %s, executable mapping %s. Under a policy the type\n"
               "   decides, not the self-lock; policyd's type is measured by tests/test_rogue.c (3 checks not counted).\n",
               tn, spawn1 || spawn2 ? "works" : "fails", x != MAP_FAILED ? "works" : "fails");
    } else {
        CHECK(!spawn1, "spawn %s still works", sp);
        CHECK(x == MAP_FAILED, "executable memory can still be mapped");
        CHECK(!spawn2, "spawn works after the attempted unlock: the lock did not hold");
    }
    int high = pthread_setschedparam(pthread_self(), SCHED_FIFO, &prm) == 0;
    pthread_setschedparam(pthread_self(), SCHED_RR, &rr);
    printf("   note: raising itself to FIFO 60 after the lock %s (before: %s). Abilities do not cover the non-root\n"
           "   priority range (procnto -P: %s; 63 is the ceiling by default, above armd's 50). The secure image\n"
           "   lowers it to 40 and gives policyd's type no priority ability: counted by tests/test_rogue.c.\n",
           high ? "works" : "fails", prio_before ? "works" : "fails", cap ? cap : "default");
    printf("   note: signalling a process of the same user after the lock %s. PROCMGR_AID_SIGNAL governs other\n"
           "   users' processes, so two policies under one uid can still signal each other.\n",
           kill(sib, 0) == 0 ? "works" : "fails");

    printf("5. lq_msgsend(): kernel timeouts on SEND and REPLY (TimerTimeout)\n");
    char s[8] = "x", r[8];
    double t0 = now_ms();
    long rc = lq_msgsend(coid_noreply, s, sizeof s, r, sizeof r, 50000000ull);
    double dt = now_ms() - t0;
    CHECK(rc == -1 && errno == ETIMEDOUT, "server that never replies: rc %ld errno %s", rc, strerror(errno));
    CHECK(dt >= 45 && dt < 150, "REPLY-blocked timeout took %.1f ms (bound 50 ms)", dt);
    t0 = now_ms();
    rc = lq_msgsend(coid_dead, s, sizeof s, r, sizeof r, 50000000ull);
    dt = now_ms() - t0;
    CHECK(rc == -1 && errno == ETIMEDOUT, "server that never receives: rc %ld errno %s", rc, strerror(errno));
    CHECK(dt >= 45 && dt < 150, "SEND-blocked timeout took %.1f ms (bound 50 ms)", dt);

    printf("%d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
