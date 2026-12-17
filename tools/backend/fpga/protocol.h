/* Wire protocol shared by the FPGA FreeRKNPU provider and the board service.
 *
 * The service, not the client, owns the cable, the lease, the image gate and
 * the JTAG session. The client may submit only an admitted final command
 * stream plus already-packed BO bytes; it never sends tensor operations or
 * receives a way to address the board directly.
 */
#pragma once
#include <stdint.h>

#define RKFPGA_PROTOCOL 1u
#define RKFPGA_MAGIC 0x524b4647u /* "RKFG" */
#define RKFPGA_MAX_WORDS 49u

enum rkfpga_op {
    RKFPGA_OP_HELLO = 1,
    RKFPGA_OP_ALLOC = 2,
    RKFPGA_OP_WRITE = 3,
    RKFPGA_OP_READ = 4,
    RKFPGA_OP_SUBMIT = 5,
    RKFPGA_OP_FREE = 6,
    RKFPGA_OP_CLOSE = 7,
    RKFPGA_OP_ACK = 8,
};

struct rkfpga_header {
    uint32_t magic;
    uint32_t op;
    uint32_t len;
};

struct rkfpga_hello {
    uint32_t version;
    uint8_t image_sha256[32];
    uint32_t source_tag;
};

struct rkfpga_hello_reply {
    int32_t status;
    uint32_t version;
    uint32_t aperture_bytes;
    uint32_t max_bo_bytes;
    uint32_t max_m;
    uint32_t max_n;
    uint32_t max_k;
    uint32_t flags;
};

struct rkfpga_alloc {
    uint32_t bytes;
    uint32_t align;
};

struct rkfpga_alloc_reply {
    int32_t status;
    uint32_t handle;
    uint32_t address;
};

struct rkfpga_range {
    uint32_t handle;
    uint32_t offset;
    uint32_t bytes;
};

struct rkfpga_submit {
    uint32_t handle;
    uint32_t offset;
    uint32_t amount;
    uint32_t tag;
    uint32_t timeout_ms;
};

struct rkfpga_submit_reply {
    int32_t status;
    uint32_t tag;
    uint32_t tasks;
    uint32_t error_code;
};
