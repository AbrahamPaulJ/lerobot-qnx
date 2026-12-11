/* dxl: Dynamixel Protocol 2.0 over a byte stream (see dxl.h). Plain C, no allocation, used by armd's control thread
 * only (one owner per bus, so no locking). */
#include "dxl.h"

#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

/* ---------------- CRC-16 (Robotis: poly 0x8005, init 0, MSB first) ---------------- */

uint16_t dxl_crc16(const uint8_t* data, size_t n) {
    uint16_t crc = 0;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; b++) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x8005) : (uint16_t)(crc << 1);
    }
    return crc;
}

/* ---------------- packets ---------------- */

size_t dxl_build(uint8_t* out, size_t cap, uint8_t id, uint8_t inst, const uint8_t* params, size_t n) {
    if (cap < 10) return 0;
    size_t w = 0;
    out[w++] = 0xFF; out[w++] = 0xFF; out[w++] = 0xFD; out[w++] = 0x00;
    out[w++] = id;
    size_t len_at = w;
    w += 2;
    size_t body = w;
    out[w++] = inst;
    for (size_t i = 0; i < n; i++) {
        if (w + 4 > cap) return 0;
        out[w++] = params[i];
        /* stuffing: FF FF FD inside the body gets an extra FD */
        if (w - body >= 3 && out[w - 3] == 0xFF && out[w - 2] == 0xFF && out[w - 1] == 0xFD) out[w++] = 0xFD;
    }
    size_t len = (w - body) + 2; /* INST + PARAMS (stuffed) + CRC */
    out[len_at] = (uint8_t)(len & 0xFF);
    out[len_at + 1] = (uint8_t)(len >> 8);
    if (w + 2 > cap) return 0;
    uint16_t crc = dxl_crc16(out, w);
    out[w++] = (uint8_t)(crc & 0xFF);
    out[w++] = (uint8_t)(crc >> 8);
    return w;
}

int dxl_parse(const uint8_t* buf, size_t len, size_t* consumed, uint8_t* id, uint8_t* inst, uint8_t* params,
              size_t* nparams) {
    *consumed = 0;
    /* find a header */
    size_t h = 0;
    while (h + 4 <= len && !(buf[h] == 0xFF && buf[h + 1] == 0xFF && buf[h + 2] == 0xFD && buf[h + 3] == 0x00)) h++;
    if (h > 0) { *consumed = h; return -2; }
    if (len < 7) return 0;
    size_t plen = (size_t)buf[5] | ((size_t)buf[6] << 8);
    if (plen < 3 || plen > DXL_MAX_PACKET) { *consumed = 1; return -2; } /* not a real header: resync */
    size_t total = 7 + plen;
    if (len < total) return 0;
    uint16_t crc = (uint16_t)(buf[total - 2] | (buf[total - 1] << 8));
    if (dxl_crc16(buf, total - 2) != crc) { *consumed = total; return -1; }
    *id = buf[4];
    *inst = buf[7];
    /* unstuff the parameters */
    size_t n = 0;
    for (size_t i = 8; i < total - 2; i++) {
        if (i >= 10 && buf[i] == 0xFD && buf[i - 1] == 0xFD && buf[i - 2] == 0xFF && buf[i - 3] == 0xFF) continue;
        params[n++] = buf[i];
    }
    *nparams = n;
    *consumed = total;
    return 1;
}

/* ---------------- transport ---------------- */

static int open_tcp(const char* hostport) {
    char host[64];
    const char* colon = strrchr(hostport, ':');
    if (!colon || (size_t)(colon - hostport) >= sizeof host) { errno = EINVAL; return -1; }
    memcpy(host, hostport, (size_t)(colon - hostport));
    host[colon - hostport] = 0;
    struct addrinfo hints = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM}, *ai;
    if (getaddrinfo(host, colon + 1, &hints, &ai) != 0) { errno = EHOSTUNREACH; return -1; }
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd >= 0 && connect(fd, ai->ai_addr, ai->ai_addrlen) != 0) { close(fd); fd = -1; }
    freeaddrinfo(ai);
    if (fd >= 0) {
        int one = 1;
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    }
    return fd;
}

static int open_serial(const char* path) {
    int fd = open(path, O_RDWR | O_NOCTTY);
    if (fd < 0) return -1;
    struct termios t;
    if (tcgetattr(fd, &t) == 0) {
        cfmakeraw(&t);
        cfsetispeed(&t, 1000000);  /* QNX speed_t is the baud rate itself; ALOHA's servos run at 1 Mbps */
        cfsetospeed(&t, 1000000);
        t.c_cc[VMIN] = 0;
        t.c_cc[VTIME] = 0;
        tcsetattr(fd, TCSANOW, &t);
    }
    return fd;
}

int dxl_open(dxl_bus_t* bus, const char* spec) {
    memset(bus, 0, sizeof *bus);
    snprintf(bus->spec, sizeof bus->spec, "%s", spec);
    bus->fd = strncmp(spec, "tcp:", 4) == 0 ? open_tcp(spec + 4) : open_serial(spec);
    return bus->fd < 0 ? -1 : 0;
}

void dxl_close(dxl_bus_t* bus) {
    if (bus->fd >= 0) close(bus->fd);
    bus->fd = -1;
}

static int send_packet(dxl_bus_t* bus, uint8_t id, uint8_t inst, const uint8_t* params, size_t n) {
    uint8_t pkt[DXL_MAX_PACKET + 64];
    size_t len = dxl_build(pkt, sizeof pkt, id, inst, params, n);
    if (len == 0) return -1;
    /* anything still buffered, or still arriving, belongs to an earlier transaction that timed out: drop it, or a
     * late reply from the same servo could be taken for this one's */
    bus->rx_n = 0;
    for (;;) {
        struct pollfd p = {.fd = bus->fd, .events = POLLIN};
        if (poll(&p, 1, 0) <= 0) break;
        uint8_t junk[256];
        if (read(bus->fd, junk, sizeof junk) <= 0) break;
        bus->bad_packets++;
    }
    for (size_t off = 0; off < len;) {
        ssize_t w = write(bus->fd, pkt + off, len - off);
        if (w <= 0) return -1;
        off += (size_t)w;
    }
    bus->tx_packets++;
    return 0;
}

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

/* read one status packet before the deadline; returns 1 on success, 0 on timeout */
static int recv_status(dxl_bus_t* bus, long deadline, uint8_t* id, uint8_t* params, size_t* n) {
    for (;;) {
        while (bus->rx_n > 0) {
            size_t used;
            uint8_t inst;
            int r = dxl_parse(bus->rx, bus->rx_n, &used, id, &inst, params, n);
            if (r == 0) break;
            memmove(bus->rx, bus->rx + used, bus->rx_n - used);
            bus->rx_n -= used;
            if (r == -1) bus->crc_errors++;
            if (r == -2) bus->bad_packets++;
            if (r == 1 && inst == DXL_INST_STATUS && *n >= 1) { bus->rx_packets++; return 1; }
        }
        long left = deadline - now_ms();
        if (left <= 0) return 0;
        struct pollfd p = {.fd = bus->fd, .events = POLLIN};
        if (poll(&p, 1, (int)left) <= 0) return 0;
        if (bus->rx_n == sizeof bus->rx) bus->rx_n = 0; /* junk filled the buffer */
        ssize_t r = read(bus->fd, bus->rx + bus->rx_n, sizeof bus->rx - bus->rx_n);
        if (r <= 0) return 0;
        bus->rx_n += (size_t)r;
    }
}

/* expect: number of status parameters (error byte included) a correct reply has */
static int transact(dxl_bus_t* bus, uint8_t id, uint8_t inst, const uint8_t* p, size_t n, uint8_t* reply,
                    size_t* nreply, size_t expect, int timeout_ms) {
    if (send_packet(bus, id, inst, p, n) != 0) return -1;
    long deadline = now_ms() + timeout_ms;
    uint8_t rid;
    while (recv_status(bus, deadline, &rid, reply, nreply)) {
        if (rid == id && *nreply == expect) return reply[0];
        bus->bad_packets++; /* someone else's reply, or the wrong shape: not ours */
    }
    bus->timeouts++;
    return -1;
}

/* ---------------- instructions ---------------- */

int dxl_ping(dxl_bus_t* bus, uint8_t id, uint16_t* model, int timeout_ms) {
    uint8_t r[DXL_MAX_PACKET];
    size_t n;
    int e = transact(bus, id, DXL_INST_PING, NULL, 0, r, &n, 4, timeout_ms); /* error, model (2), firmware */
    if (e >= 0 && model) *model = (uint16_t)(r[1] | (r[2] << 8));
    return e;
}

int dxl_read(dxl_bus_t* bus, uint8_t id, uint16_t addr, void* data, uint16_t len, int timeout_ms) {
    uint8_t p[4] = {(uint8_t)addr, (uint8_t)(addr >> 8), (uint8_t)len, (uint8_t)(len >> 8)};
    uint8_t r[DXL_MAX_PACKET];
    size_t n;
    int e = transact(bus, id, DXL_INST_READ, p, sizeof p, r, &n, 1u + len, timeout_ms);
    if (e < 0) return -1;
    memcpy(data, r + 1, len);
    return e;
}

int dxl_write(dxl_bus_t* bus, uint8_t id, uint16_t addr, const void* data, uint16_t len, int timeout_ms) {
    uint8_t p[DXL_MAX_PACKET];
    if (len + 2u > sizeof p) return -1;
    p[0] = (uint8_t)addr;
    p[1] = (uint8_t)(addr >> 8);
    memcpy(p + 2, data, len);
    uint8_t r[DXL_MAX_PACKET];
    size_t n;
    return transact(bus, id, DXL_INST_WRITE, p, 2u + len, r, &n, 1, timeout_ms);
}

int dxl_reboot(dxl_bus_t* bus, uint8_t id, int timeout_ms) {
    uint8_t r[DXL_MAX_PACKET];
    size_t n;
    return transact(bus, id, DXL_INST_REBOOT, NULL, 0, r, &n, 1, timeout_ms);
}

int dxl_sync_write(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, const uint8_t* data, int n) {
    uint8_t p[DXL_MAX_PACKET];
    size_t w = 0;
    p[w++] = (uint8_t)addr; p[w++] = (uint8_t)(addr >> 8);
    p[w++] = (uint8_t)len;  p[w++] = (uint8_t)(len >> 8);
    for (int i = 0; i < n; i++) {
        if (w + 1 + len > sizeof p) return -1;
        p[w++] = ids[i];
        memcpy(p + w, data + (size_t)i * len, len);
        w += len;
    }
    return send_packet(bus, DXL_BROADCAST, DXL_INST_SYNC_WRITE, p, w);
}

int dxl_sync_read_send(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, int n) {
    uint8_t p[DXL_MAX_PACKET];
    size_t w = 0;
    p[w++] = (uint8_t)addr; p[w++] = (uint8_t)(addr >> 8);
    p[w++] = (uint8_t)len;  p[w++] = (uint8_t)(len >> 8);
    for (int i = 0; i < n && w < sizeof p; i++) p[w++] = ids[i];
    return send_packet(bus, DXL_BROADCAST, DXL_INST_SYNC_READ, p, w);
}

int dxl_sync_read_collect(dxl_bus_t* bus, uint16_t len, const uint8_t* ids, int n, uint8_t* out, uint8_t* err,
                          long deadline_ms) {
    for (int i = 0; i < n; i++) err[i] = 0xFF;
    int got = 0;
    uint8_t r[DXL_MAX_PACKET], rid;
    size_t nr;
    while (got < n && recv_status(bus, deadline_ms, &rid, r, &nr)) {
        for (int i = 0; i < n; i++) {
            if (ids[i] != rid || err[i] != 0xFF) continue;
            if (nr != 1u + len) { bus->bad_packets++; break; }
            err[i] = r[0];
            memcpy(out + (size_t)i * len, r + 1, len);
            got++;
            break;
        }
    }
    if (got < n) bus->timeouts++;
    return got;
}

long dxl_deadline(int timeout_ms) { return now_ms() + timeout_ms; }

int dxl_sync_read(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, int n, uint8_t* out, uint8_t* err,
                  int timeout_ms) {
    for (int i = 0; i < n; i++) err[i] = 0xFF;
    if (dxl_sync_read_send(bus, addr, len, ids, n) != 0) return -1;
    return dxl_sync_read_collect(bus, len, ids, n, out, err, now_ms() + timeout_ms);
}
