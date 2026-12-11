/* Unit tests for src/dxl.c (Dynamixel Protocol 2.0), run on the QNX target by tests/run-on-target.sh.
 * Reference packet: the Robotis e-manual's Ping example for ID 1. */
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "../src/dxl.h"

static int pass, fail;
#define CHECK(c, ...) do { if (c) pass++; else { fail++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void hex(const char* tag, const uint8_t* b, size_t n) {
    printf("  %s:", tag);
    for (size_t i = 0; i < n; i++) printf(" %02X", b[i]);
    printf("\n");
}

/* a fake servo 4 on the far end of a socket pair: waits for one request, then sends a stale Sync Read reply from
 * servo 4 (present position, 4 data bytes) followed by the real reply to a 1-byte Read (hardware error 0x20) */
static void* fake_servo(void* arg) {
    int fd = *(int*)arg;
    uint8_t req[64], pkt[64];
    if (read(fd, req, sizeof req) <= 0) return NULL;
    uint8_t stale[] = {0x80, 0xBC, 0x07, 0x00, 0x00};
    size_t n = dxl_build(pkt, sizeof pkt, 4, DXL_INST_STATUS, stale, sizeof stale);
    if (write(fd, pkt, n) < 0) return NULL;
    uint8_t real[] = {0x80, 0x20};
    n = dxl_build(pkt, sizeof pkt, 4, DXL_INST_STATUS, real, sizeof real);
    if (write(fd, pkt, n) < 0) return NULL;
    return NULL;
}

int main(void) {
    uint8_t pkt[DXL_MAX_PACKET + 64], params[DXL_MAX_PACKET], id, inst;
    size_t n, used, np;

    printf("1. ping packet for ID 1 matches the Robotis manual\n");
    static const uint8_t ping1[] = {0xFF, 0xFF, 0xFD, 0x00, 0x01, 0x03, 0x00, 0x01, 0x19, 0x4E};
    n = dxl_build(pkt, sizeof pkt, 1, DXL_INST_PING, NULL, 0);
    hex("built", pkt, n);
    CHECK(n == sizeof ping1 && memcmp(pkt, ping1, n) == 0, "ping packet differs from the manual");
    CHECK(dxl_crc16(ping1, 8) == 0x4E19, "crc of the manual's ping = 0x%04X", dxl_crc16(ping1, 8));

    printf("2. parse round trip\n");
    uint8_t wp[] = {116, 0, 0x00, 0x08, 0x00, 0x00}; /* write goal position 2048 */
    n = dxl_build(pkt, sizeof pkt, 7, DXL_INST_WRITE, wp, sizeof wp);
    CHECK(dxl_parse(pkt, n, &used, &id, &inst, params, &np) == 1, "parse failed");
    CHECK(used == n && id == 7 && inst == DXL_INST_WRITE && np == sizeof wp && memcmp(params, wp, np) == 0,
          "fields differ (id %u inst %u np %zu)", id, inst, np);

    printf("3. byte stuffing: FF FF FD inside the parameters\n");
    uint8_t sp[] = {0x10, 0xFF, 0xFF, 0xFD, 0x20, 0xFF, 0xFF, 0xFD, 0xFD};
    n = dxl_build(pkt, sizeof pkt, 3, DXL_INST_WRITE, sp, sizeof sp);
    hex("stuffed", pkt, n);
    int headers = 0;
    for (size_t i = 1; i + 3 < n; i++)
        if (pkt[i] == 0xFF && pkt[i + 1] == 0xFF && pkt[i + 2] == 0xFD && pkt[i + 3] == 0x00) headers++;
    CHECK(headers == 0, "a header pattern appears inside the packet");
    CHECK((size_t)(pkt[5] | pkt[6] << 8) == 1 + sizeof sp + 2 + 2, "length field %u (expected 2 stuffing bytes)",
          pkt[5] | pkt[6] << 8);
    CHECK(dxl_parse(pkt, n, &used, &id, &inst, params, &np) == 1 && np == sizeof sp && memcmp(params, sp, np) == 0,
          "unstuffed parameters differ");

    printf("4. corrupted CRC is rejected, the packet is skipped\n");
    n = dxl_build(pkt, sizeof pkt, 1, DXL_INST_PING, NULL, 0);
    pkt[n - 1] ^= 0x01;
    CHECK(dxl_parse(pkt, n, &used, &id, &inst, params, &np) == -1 && used == n, "bad CRC not detected");

    printf("5. garbage before a header is skipped, a split packet waits for more bytes\n");
    uint8_t stream[64] = {0x00, 0x12, 0xFF, 0x34};
    size_t pn = dxl_build(stream + 4, sizeof stream - 4, 9, DXL_INST_PING, NULL, 0);
    CHECK(dxl_parse(stream, 4 + pn, &used, &id, &inst, params, &np) == -2 && used == 4, "garbage: used %zu", used);
    CHECK(dxl_parse(stream + 4, pn - 3, &used, &id, &inst, params, &np) == 0, "a partial packet was accepted");
    CHECK(dxl_parse(stream + 4, pn, &used, &id, &inst, params, &np) == 1 && id == 9, "packet after garbage lost");

    printf("6. sync write layout: addr, len, then ID + data for each servo\n");
    uint8_t ids[3] = {1, 2, 3}, data[12];
    for (int i = 0; i < 12; i++) data[i] = (uint8_t)(i + 1);
    uint8_t swp[4 + 3 * 5];
    size_t w = 0;
    swp[w++] = DXL_ADDR_GOAL_POSITION; swp[w++] = 0; swp[w++] = 4; swp[w++] = 0;
    for (int i = 0; i < 3; i++) { swp[w++] = ids[i]; memcpy(swp + w, data + 4 * i, 4); w += 4; }
    n = dxl_build(pkt, sizeof pkt, DXL_BROADCAST, DXL_INST_SYNC_WRITE, swp, w);
    CHECK(dxl_parse(pkt, n, &used, &id, &inst, params, &np) == 1 && id == DXL_BROADCAST && np == w &&
          params[4] == 1 && params[9] == 2 && params[14] == 3, "sync write layout");

    printf("7. position conversion: 2048 = 0 rad, 4096 = one turn, clamped to 0..4095\n");
    CHECK(dxl_rad_to_pos(0) == 2048, "0 rad -> %d", dxl_rad_to_pos(0));
    CHECK(dxl_rad_to_pos(3.14159265f / 2) == 3072, "pi/2 -> %d", dxl_rad_to_pos(3.14159265f / 2));
    CHECK(dxl_rad_to_pos(-10) == 0 && dxl_rad_to_pos(10) == 4095, "clamp");
    float back = dxl_pos_to_rad(dxl_rad_to_pos(0.7f));
    CHECK(back > 0.7f - 0.0008f && back < 0.7f + 0.0008f, "round trip 0.7 -> %f (one step is 0.0015 rad)", back);

    printf("8. a late reply from the same servo is not taken for this transaction's\n");
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    dxl_bus_t bus = {.fd = sv[0]};
    pthread_t th;
    pthread_create(&th, NULL, fake_servo, &sv[1]);
    uint8_t hw = 0;
    int e = dxl_read(&bus, 4, DXL_ADDR_HARDWARE_ERROR, &hw, 1, 200);
    pthread_join(th, NULL);
    CHECK(e == 0x80 && hw == 0x20, "read returned error 0x%02x, hardware error 0x%02x (expected 0x80, 0x20)", e, hw);
    CHECK(bus.bad_packets == 1, "stale packet counted: %u", bus.bad_packets);
    close(sv[0]);
    close(sv[1]);

    printf("%d passed, %d failed\n", pass, fail);
    return fail != 0;
}
