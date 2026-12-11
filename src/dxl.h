/* dxl: Dynamixel Protocol 2.0 over a byte stream, for armd's servo buses.
 *
 * ALOHA (the robot the LeRobot policy was trained on) drives its arms with Dynamixel X-series servos on a 1 Mbps
 * half-duplex bus, through a USB-serial adapter (U2D2). On QNX hardware that adapter is a USB serial device
 * (devc-serusb, e.g. /dev/serusb1). In this project the bus is emulated by sim/servo_bus.py and reached over TCP
 * ("tcp:host:port"), because QEMU's emulated UART is far too slow for a 50 Hz bus. The bytes are the same either way.
 *
 * Packet (instruction and status):
 *   FF FF FD 00 | ID | LEN_L LEN_H | INST | PARAMS... | CRC_L CRC_H
 *   LEN = bytes after the length field (INST + PARAMS + CRC). A status packet has INST 0x55 and PARAMS[0] = error.
 *   Byte stuffing: inside INST..PARAMS, every FF FF FD is sent as FF FF FD FD, so it never looks like a header.
 *   CRC-16: polynomial 0x8005, initial value 0, no reflection, over everything before the CRC (after stuffing).
 */
#ifndef DXL_H
#define DXL_H

#include <stddef.h>
#include <stdint.h>

#define DXL_BROADCAST    0xFE
#define DXL_MAX_PACKET   512

enum {
    DXL_INST_PING = 0x01,
    DXL_INST_READ = 0x02,
    DXL_INST_WRITE = 0x03,
    DXL_INST_REBOOT = 0x08,
    DXL_INST_STATUS = 0x55,
    DXL_INST_SYNC_READ = 0x82,
    DXL_INST_SYNC_WRITE = 0x83,
};

/* X-series (XM430/XM540) control table, the fields we use */
#define DXL_ADDR_MODEL_NUMBER     0   /* 2 bytes */
#define DXL_ADDR_TORQUE_ENABLE   64   /* 1 byte */
#define DXL_ADDR_HARDWARE_ERROR  70   /* 1 byte, bits below */
#define DXL_ADDR_GOAL_POSITION  116   /* 4 bytes, 0..4095 = one turn, 2048 = 0 rad */
#define DXL_ADDR_PRESENT_POSITION 132 /* 4 bytes */
#define DXL_ADDR_PRESENT_TEMPERATURE 146

/* status error byte: bit 7 = hardware alert (read DXL_ADDR_HARDWARE_ERROR), bits 0..6 = packet error number */
#define DXL_ERR_ALERT 0x80
#define DXL_HW_INPUT_VOLTAGE 0x01
#define DXL_HW_OVERHEATING   0x04
#define DXL_HW_ENCODER       0x08
#define DXL_HW_SHOCK         0x10
#define DXL_HW_OVERLOAD      0x20

typedef struct {
    int fd;
    char spec[64];
    uint8_t rx[2 * DXL_MAX_PACKET];
    size_t rx_n;
    /* counters, since open */
    uint32_t tx_packets, rx_packets, crc_errors, timeouts, retries, bad_packets;
} dxl_bus_t;

int dxl_open(dxl_bus_t* bus, const char* spec); /* "tcp:HOST:PORT" or a serial device path (1 Mbps, raw) */
void dxl_close(dxl_bus_t* bus);

uint16_t dxl_crc16(const uint8_t* data, size_t n);
/* build an instruction packet into out (stuffed, with CRC); returns its length or 0 if it does not fit */
size_t dxl_build(uint8_t* out, size_t cap, uint8_t id, uint8_t inst, const uint8_t* params, size_t n);
/* parse one packet at the start of buf. Returns 1 = packet (fields filled, params unstuffed), 0 = need more bytes,
 * -1 = CRC error (skip *consumed bytes), -2 = no header here (skip *consumed bytes) */
int dxl_parse(const uint8_t* buf, size_t len, size_t* consumed, uint8_t* id, uint8_t* inst, uint8_t* params,
              size_t* nparams);

/* transactions; timeouts in ms. Return the status error byte (>= 0) or -1 on timeout / bad reply */
int dxl_ping(dxl_bus_t* bus, uint8_t id, uint16_t* model, int timeout_ms);
int dxl_read(dxl_bus_t* bus, uint8_t id, uint16_t addr, void* data, uint16_t len, int timeout_ms);
int dxl_write(dxl_bus_t* bus, uint8_t id, uint16_t addr, const void* data, uint16_t len, int timeout_ms);
int dxl_reboot(dxl_bus_t* bus, uint8_t id, int timeout_ms);
/* no status replies (broadcast) */
int dxl_sync_write(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, const uint8_t* data, int n);
/* each servo in ids replies in turn; out[i*len..] and err[i] are filled for those that answered (err[i] = 0xFF for
 * those that did not). Returns how many answered. */
int dxl_sync_read(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, int n, uint8_t* out, uint8_t* err,
                  int timeout_ms);

/* the same in two halves, so several buses can be read in parallel: send on each, then collect each */
int dxl_sync_read_send(dxl_bus_t* bus, uint16_t addr, uint16_t len, const uint8_t* ids, int n);
int dxl_sync_read_collect(dxl_bus_t* bus, uint16_t len, const uint8_t* ids, int n, uint8_t* out, uint8_t* err,
                          long deadline_ms);
long dxl_deadline(int timeout_ms); /* now + timeout, on the clock dxl_sync_read_collect uses */

static inline int32_t dxl_rad_to_pos(float rad) {
    float p = 2048.0f + rad * (4096.0f / 6.28318530718f);
    if (p < 0) p = 0;
    if (p > 4095) p = 4095;
    return (int32_t)(p + 0.5f);
}
static inline float dxl_pos_to_rad(int32_t pos) { return (float)(pos - 2048) * (6.28318530718f / 4096.0f); }

#endif
