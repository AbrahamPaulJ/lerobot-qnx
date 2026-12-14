/* lq_secure.h: three QNX mechanisms that keep the learned process (policyd) contained.
 *
 * lq_enter_run_type(): on an image with a security policy (config/secpol/lerobot.secpol), policyd starts with the
 * type policyd_t, which may read its model and libraries from disk. Once the model is loaded it switches itself to
 * the derived type policyd_t__run (secpol_transition_type), which has a channel to armd and to camd and nothing
 * else: no network, no spawn, no other server, no way back. The kernel enforces it whatever the process does
 * afterwards. On an image without a policy the call reports ENOTSUP and changes nothing.
 *
 * lq_lock_abilities(): after policyd has loaded its model it needs nothing privileged: it computes, sends messages
 * to armd and to camd (the camera).    So it denies itself, and locks, the process-manager abilities a misbehaving
 * model runtime could misuse: creating processes (spawn, fork), changing identity (setuid/setgid), signalling other
 * processes (such as its own standby), physical memory, interrupts and I/O privileges, executable mappings (no code
 * can be loaded or generated after the lock), tracing or debugging other processes, the clock, reboot and power,
 * path-space registration. Both the root and the non-root domain, so it holds even if it regained root.
 * A list, not "everything" (PROCMGR_AID_EOL with flags): that also denied io-sock's connect(), and policyd connects
 * to its camera after loading the model (found by tests/test_secure.c; the camera is camd now).
 *
 * Note what abilities do not cover: a non-root process may raise its own priority up to the non-root ceiling
 * (procnto -P, 63 by default) without any ability. PROCMGR_AID_PRIORITY only governs going above it.
 *
 * lq_msgsend(): MsgSend with a kernel timeout (TimerTimeout) on the SEND and REPLY blocked states. If armd does not
 * receive the message in time (its dispatch thread stuck or gone), the kernel unblocks policyd with ETIMEDOUT and it
 * reconnects. A REPLY timeout unblocks at once only on a channel without _NTO_CHF_UNBLOCK; on a resource manager's
 * channel (armd's has that flag) the kernel first notifies the server, and the sender waits for its answer.
 */
#ifndef LQ_SECURE_H
#define LQ_SECURE_H

#include <errno.h>
#include <stdint.h>
#include <time.h>

#include <sys/neutrino.h>
#include <sys/procmgr.h>
#include <secpol/secpol.h>

/* 0: now policyd_t__run. -1: no change (errno ENOTSUP: no security policy on this image). */
static inline int lq_enter_run_type(void) { return secpol_transition_type(NULL, NULL, 0); }

#define LQ_DENY(aid) (PROCMGR_ADN_ROOT | PROCMGR_ADN_NONROOT | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | (aid))

static inline int lq_lock_abilities(void) {
    return procmgr_ability(0,
        LQ_DENY(PROCMGR_AID_SPAWN), LQ_DENY(PROCMGR_AID_FORK), LQ_DENY(PROCMGR_AID_SPAWN_SETUID),
        LQ_DENY(PROCMGR_AID_SPAWN_SETGID), LQ_DENY(PROCMGR_AID_SETUID), LQ_DENY(PROCMGR_AID_SETGID),
        LQ_DENY(PROCMGR_AID_SIGNAL), LQ_DENY(PROCMGR_AID_PRIORITY), LQ_DENY(PROCMGR_AID_IO),
        LQ_DENY(PROCMGR_AID_INTERRUPT), LQ_DENY(PROCMGR_AID_MEM_PHYS), LQ_DENY(PROCMGR_AID_MEM_ADD),
        LQ_DENY(PROCMGR_AID_MEM_SPECIAL), LQ_DENY(PROCMGR_AID_MEM_PEER), LQ_DENY(PROCMGR_AID_MEM_LOCK),
        LQ_DENY(PROCMGR_AID_PROT_EXEC), LQ_DENY(PROCMGR_AID_PROT_WRITE_AND_EXEC), LQ_DENY(PROCMGR_AID_TRACE),
        LQ_DENY(PROCMGR_AID_XPROCESS_DEBUG), LQ_DENY(PROCMGR_AID_XPROCESS_MEM_READ), LQ_DENY(PROCMGR_AID_CLOCKSET),
        LQ_DENY(PROCMGR_AID_REBOOT), LQ_DENY(PROCMGR_AID_POWER), LQ_DENY(PROCMGR_AID_PATHSPACE),
        LQ_DENY(PROCMGR_AID_RUNSTATE), LQ_DENY(PROCMGR_AID_CPUMODE), LQ_DENY(PROCMGR_AID_CHROOT),
        PROCMGR_AID_EOL);
}

static inline long lq_msgsend(int coid, const void* smsg, size_t sbytes, void* rmsg, size_t rbytes,
                              uint64_t timeout_ns) {
    TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &timeout_ns, NULL);
    return MsgSend(coid, smsg, sbytes, rmsg, rbytes);
}

#endif
