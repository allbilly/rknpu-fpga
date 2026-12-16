/* FreeRKNPU-compatible FPGA provider for the accepted unified YPCB image.
 *
 * The GGML adapter and the FreeRKNPU ABI stay shared. This library is the
 * target-specific runtime: it packs F16 operands into the compact profile,
 * emits the exact 45-body/4-tail stream already validated against the pinned
 * production writer, and submits only those words plus BO bytes to the
 * supervised board service over a Unix socket.
 *
 * It never opens JTAG, programs the FPGA, resets fabric state, or performs
 * arithmetic/layout repair on results. Unsupported geometry fails closed.
 */
#define _GNU_SOURCE
#include "freerknpu.h"
#include "protocol.h"

#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#define APERTURE_DEFAULT (64u * 1024u)

struct freerknpu_device {
    int fd;
    pthread_mutex_t lock;
    uint32_t tag;
    uint32_t max_m, max_n, max_k, max_bo, aperture;
};

struct freerknpu_weight {
    struct freerknpu_device *dev;
    uint32_t handle, address, n, k, ai, ao;
    uint8_t *packed;
    int valid;
};

static int write_full(int fd, const void *data, size_t bytes) {
    const char *p = data;
    while (bytes) {
        ssize_t n = write(fd, p, bytes);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -errno;
        }
        if (n == 0)
            return -EIO;
        p += n;
        bytes -= (size_t)n;
    }
    return 0;
}

static int read_full(int fd, void *data, size_t bytes) {
    char *p = data;
    while (bytes) {
        ssize_t n = read(fd, p, bytes);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -errno;
        }
        if (n == 0)
            return -EIO;
        p += n;
        bytes -= (size_t)n;
    }
    return 0;
}

static int call_begin(struct freerknpu_device *dev, uint32_t op, uint32_t len) {
    struct rkfpga_header h = {RKFPGA_MAGIC, op, len};
    return write_full(dev->fd, &h, sizeof(h));
}

/* Read a reply header and return a pointer to the caller-provided payload. */
static int call_end(struct freerknpu_device *dev, uint32_t op, void *payload,
                    uint32_t capacity) {
    struct rkfpga_header h;
    int rc = read_full(dev->fd, &h, sizeof(h));
    if (rc)
        return rc;
    if (h.magic != RKFPGA_MAGIC || h.op != op || h.len > capacity)
        return -EPROTO;
    return read_full(dev->fd, payload, h.len);
}

static int status_of(const void *payload) {
    int32_t status;
    memcpy(&status, payload, sizeof(status));
    return status < 0 ? status : 0;
}

static uint32_t align32(uint32_t value) { return (value + 31u) & ~31u; }

static int geometry(uint32_t m, uint32_t n, uint32_t k, uint32_t *ai_out,
                    uint32_t *ao_out) {
    if (!m || m > 2047 || !n || !k)
        return -EINVAL;
    uint32_t ai = align32(k), ao = align32(n);
    if (ai < ao || ai > 4096 || ao > 16383)
        return -EINVAL;
    if (m != 1 && ai > 384)
        return -EINVAL;
    if ((uint64_t)m * ai * 2 > 327680u || (uint64_t)ao * ai * 2 > 360448u)
        return -EINVAL;
    if (((m * ai * 2u + 32767u) >> 15) > 12u)
        return -EINVAL;
    *ai_out = ai;
    *ao_out = ao;
    return 0;
}

static int alloc_bo(struct freerknpu_device *dev, uint32_t bytes,
                    uint32_t *handle, uint32_t *address) {
    struct rkfpga_alloc request = {bytes, 16};
    struct rkfpga_alloc_reply reply;
    int rc = call_begin(dev, RKFPGA_OP_ALLOC, sizeof(request));
    if (rc)
        return rc;
    if ((rc = write_full(dev->fd, &request, sizeof(request))))
        return rc;
    if ((rc = call_end(dev, RKFPGA_OP_ALLOC, &reply, sizeof(reply))))
        return rc;
    if ((rc = status_of(&reply)))
        return rc;
    if (reply.address & 15u)
        return -EPROTO;
    *handle = reply.handle;
    *address = reply.address;
    return 0;
}

static int free_bo(struct freerknpu_device *dev, uint32_t handle) {
    int32_t status;
    int rc = call_begin(dev, RKFPGA_OP_FREE, sizeof(handle));
    if (rc)
        return rc;
    if ((rc = write_full(dev->fd, &handle, sizeof(handle))))
        return rc;
    if ((rc = call_end(dev, RKFPGA_OP_FREE, &status, sizeof(status))))
        return rc;
    return status < 0 ? status : 0;
}

static int write_bo(struct freerknpu_device *dev, uint32_t handle,
                    uint32_t offset, const void *data, uint32_t bytes) {
    int32_t status;
    uint32_t len = (uint32_t)sizeof(struct rkfpga_range) + bytes;
    struct rkfpga_range range = {handle, offset, bytes};
    int rc = call_begin(dev, RKFPGA_OP_WRITE, len);
    if (rc)
        return rc;
    if ((rc = write_full(dev->fd, &range, sizeof(range))))
        return rc;
    if (bytes && (rc = write_full(dev->fd, data, bytes)))
        return rc;
    if ((rc = call_end(dev, RKFPGA_OP_WRITE, &status, sizeof(status))))
        return rc;
    return status < 0 ? status : 0;
}

static int read_bo(struct freerknpu_device *dev, uint32_t handle,
                   uint32_t offset, void *data, uint32_t bytes) {
    struct rkfpga_range range = {handle, offset, bytes};
    int rc = call_begin(dev, RKFPGA_OP_READ, sizeof(range));
    if (rc)
        return rc;
    if ((rc = write_full(dev->fd, &range, sizeof(range))))
        return rc;
    struct {
        struct rkfpga_header header;
        int32_t status;
    } reply;
    if ((rc = read_full(dev->fd, &reply.header, sizeof(reply.header))))
        return rc;
    if (reply.header.magic != RKFPGA_MAGIC || reply.header.op != RKFPGA_OP_READ ||
        reply.header.len != sizeof(int32_t) + bytes)
        return -EPROTO;
    if ((rc = read_full(dev->fd, &reply.status, sizeof(reply.status))))
        return rc;
    if (reply.status < 0)
        return reply.status;
    return read_full(dev->fd, data, bytes);
}

static int submit_bo(struct freerknpu_device *dev, uint32_t handle,
                     uint32_t amount, uint32_t tag, uint32_t *tasks) {
    struct rkfpga_submit request = {handle, 0, amount, tag, 6000};
    struct rkfpga_submit_reply reply;
    int rc = call_begin(dev, RKFPGA_OP_SUBMIT, sizeof(request));
    if (rc)
        return rc;
    if ((rc = write_full(dev->fd, &request, sizeof(request))))
        return rc;
    if ((rc = call_end(dev, RKFPGA_OP_SUBMIT, &reply, sizeof(reply))))
        return rc;
    if ((rc = status_of(&reply)))
        return rc;
    if (reply.tag != tag || reply.error_code != 0 || !reply.tasks)
        return -EIO;
    *tasks = reply.tasks;
    return 0;
}

static int parse_hex(const char *text, uint8_t *out, size_t bytes) {
    if (!text || strlen(text) != bytes * 2)
        return -EINVAL;
    for (size_t i = 0; i < bytes; ++i) {
        unsigned value;
        if (sscanf(text + 2 * i, "%2x", &value) != 1)
            return -EINVAL;
        out[i] = (uint8_t)value;
    }
    return 0;
}

static int open_service(struct freerknpu_device **out, const char *driver) {
    if (!driver || strcmp(driver, "rknpu-fpga") != 0)
        return -ENODEV;
    const char *endpoint = getenv("RKFPGA_ENDPOINT");
    const char *image_text = getenv("RKFPGA_IMAGE_SHA256");
    const char *tag_text = getenv("RKFPGA_SOURCE_TAG");
    if (!endpoint || !*endpoint || !image_text || !tag_text)
        return -EINVAL;
    struct rkfpga_hello hello = {.version = RKFPGA_PROTOCOL};
    int rc = parse_hex(image_text, hello.image_sha256, 32);
    if (rc)
        return rc;
    unsigned long tag;
    if (strlen(tag_text) != 8 || sscanf(tag_text, "%lx", &tag) != 1)
        return -EINVAL;
    hello.source_tag = (uint32_t)tag;

    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -errno;
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    if (strlen(endpoint) >= sizeof(address.sun_path)) {
        close(fd);
        return -ENAMETOOLONG;
    }
    strcpy(address.sun_path, endpoint);
    if (connect(fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
        int error = -errno;
        close(fd);
        return error;
    }
    struct freerknpu_device *dev = calloc(1, sizeof(*dev));
    if (!dev) {
        close(fd);
        return -ENOMEM;
    }
    dev->fd = fd;
    pthread_mutex_init(&dev->lock, NULL);
    struct rkfpga_hello_reply reply;
    if ((rc = call_begin(dev, RKFPGA_OP_HELLO, sizeof(hello))) ||
        (rc = write_full(fd, &hello, sizeof(hello))) ||
        (rc = call_end(dev, RKFPGA_OP_HELLO, &reply, sizeof(reply))) ||
        (rc = status_of(&reply))) {
        close(fd);
        free(dev);
        return rc;
    }
    if (reply.version != RKFPGA_PROTOCOL || !reply.max_m || !reply.max_n ||
        !reply.max_k || !reply.aperture_bytes) {
        close(fd);
        free(dev);
        return -EPROTO;
    }
    dev->max_m = reply.max_m;
    dev->max_n = reply.max_n;
    dev->max_k = reply.max_k;
    dev->max_bo = reply.max_bo_bytes;
    dev->aperture = reply.aperture_bytes;
    *out = dev;
    return 0;
}

int freerknpu_open(struct freerknpu_device **out, const char *driver) {
    if (!out)
        return -EINVAL;
    if (!driver)
        driver = getenv("FREERKNPU_DRIVER");
    if (!driver || strcmp(driver, "auto") == 0)
        return -ENODEV;
    return open_service(out, driver);
}

int freerknpu_limits(struct freerknpu_device *dev, uint32_t *max_m,
                     uint32_t *max_n, uint32_t *max_k, uint32_t *flags) {
    if (!dev)
        return -EINVAL;
    if (max_m)
        *max_m = dev->max_m;
    if (max_n)
        *max_n = dev->max_n;
    if (max_k)
        *max_k = dev->max_k;
    if (flags)
        *flags = 1u; /* compact profile: K_padded >= N_padded */
    return 0;
}

void freerknpu_close(struct freerknpu_device *dev) {
    if (!dev)
        return;
    struct {
        struct rkfpga_header header;
    } ignored;
    if (call_begin(dev, RKFPGA_OP_CLOSE, 0) == 0)
        (void)call_end(dev, RKFPGA_OP_CLOSE, &ignored, 0);
    close(dev->fd);
    pthread_mutex_destroy(&dev->lock);
    free(dev);
}

static int pack_weight(uint8_t *dst, uint32_t n, uint32_t k, uint32_t ai,
                       uint32_t ao, const uint16_t *w) {
    memset(dst, 0, (size_t)ao * ai * 2);
    uint32_t kb_count = ai / 32;
    for (uint32_t nb = 0; nb < ao / 16; ++nb)
        for (uint32_t kb = 0; kb < kb_count; ++kb)
            for (uint32_t kernel = 0; kernel < 16; ++kernel)
                for (uint32_t ch = 0; ch < 32; ++ch) {
                    uint32_t nin = nb * 16 + kernel, kin = kb * 32 + ch;
                    if (nin < n && kin < k) {
                        uint16_t value = w[(size_t)nin * k + kin];
                        size_t index = (((size_t)nb * kb_count + kb) * 16 + kernel) * 32 + ch;
                        memcpy(dst + index * 2, &value, sizeof(value));
                    }
                }
    for (size_t i = 0; i < (size_t)ao * ai; ++i) {
        uint16_t value;
        memcpy(&value, dst + i * 2, sizeof(value));
        if ((value & 0x7C00u) == 0x7C00u)
            return -ERANGE;
    }
    return 0;
}

static int pack_input(uint8_t *dst, uint32_t m, uint32_t k, uint32_t ai,
                      const uint16_t *a) {
    memset(dst, 0, (size_t)m * ai * 2);
    for (uint32_t row = 0; row < m; ++row)
        for (uint32_t ch = 0; ch < ai; ++ch) {
            uint16_t value = ch < k ? a[(size_t)row * k + ch] : 0;
            if ((value & 0x7C00u) == 0x7C00u)
                return -ERANGE;
            memcpy(dst + ((size_t)row * ai + ch) * 2, &value, sizeof(value));
        }
    return 0;
}

static uint64_t cmd(uint32_t target, uint32_t reg, uint32_t value) {
    return ((uint64_t)target << 48) | ((uint64_t)value << 16) | reg;
}

static uint32_t grains(uint32_t ai) {
    switch (ai) {
    case 32: return 1024;
    case 64: return 512;
    case 96: return 342;
    case 128: return 256;
    case 160: return 206;
    case 192: return 172;
    case 224: return 148;
    case 256: return 128;
    case 288: return 114;
    case 320: return 104;
    case 352: return 94;
    case 384: return 86;
    default: return 80;
    }
}

/* Same field mapping as ci/llama/compact_writer.py and the pinned writer. */
static void encode(uint64_t *words, uint32_t m, uint32_t ai, uint32_t ao,
                   uint32_t input, uint32_t weight, uint32_t output) {
    static const struct { uint16_t target, reg; } keys[45] = {
        {0x1001, 0x4004}, {0x201, 0x100c}, {0x201, 0x1010}, {0x201, 0x1014},
        {0x201, 0x1020}, {0x201, 0x1024}, {0x201, 0x1028}, {0x201, 0x102c},
        {0x201, 0x1030}, {0x201, 0x1034}, {0x201, 0x1038}, {0x201, 0x1040},
        {0x201, 0x1044}, {0x201, 0x104c}, {0x201, 0x1050}, {0x201, 0x1054},
        {0x201, 0x1058}, {0x201, 0x105c}, {0x201, 0x1070}, {0x201, 0x1078},
        {0x201, 0x107c}, {0x201, 0x1080}, {0x201, 0x1084}, {0x201, 0x1088},
        {0x201, 0x1110}, {0x801, 0x3010}, {0x801, 0x3014}, {0x801, 0x3018},
        {0x801, 0x3030}, {0x1001, 0x400c}, {0x1001, 0x4010}, {0x1001, 0x4020},
        {0x1001, 0x4024}, {0x1001, 0x4030}, {0x1001, 0x4034}, {0x1001, 0x4038},
        {0x1001, 0x403c}, {0x1001, 0x4040}, {0x1001, 0x4050}, {0x1001, 0x4058},
        {0x1001, 0x405c}, {0x1001, 0x4060}, {0x1001, 0x4070}, {0x1001, 0x4084},
        {0x1001, 0x40c0},
    };
    uint32_t weight_bytes = ao * ai * 2;
    uint32_t banks = (m * ai * 2 + 32767) >> 15;
    uint32_t quarters = ao / 4;
    uint32_t values[45] = {0};
    values[0] = 0xE; values[1] = 0x20000120; values[2] = grains(ai) << 4;
    values[3] = 9; values[4] = (1u << 16) | m; values[5] = ((ai - 1) << 16) | ai;
    values[6] = 1; values[7] = m; values[8] = weight_bytes; values[9] = ai * 2;
    values[10] = 0x1010000u | ao; values[11] = ((12 - banks) << 4) | banks;
    values[12] = ai >> 5; values[13] = 11; values[14] = values[15] = 0x10000;
    values[16] = values[17] = 0x10000; values[19] = 0xF000F;
    values[20] = ai >> 3; values[22] = (1u << 16) | m; values[23] = ai;
    values[25] = 0x201; values[26] = (m - 1) << 16; values[27] = ao - 1;
    values[29] = 0x1E4; values[30] = (5u << 29) | (2u << 26) | 2;
    values[32] = 16; values[34] = m - 1;
    values[35] = ((quarters - 1) << 16) | (quarters - 1);
    values[36] = ((ao - 1) << 16) | (ao - 1); values[37] = 0x53;
    values[38] = (3u << 8) | (3u << 5) | (3u << 2) | 2;
    values[39] = ao - 1; values[40] = (m - 1) << 16; values[41] = 0x53;
    values[42] = 0x383; values[44] = 0x40;
    for (uint32_t i = 0; i < 45; ++i)
        words[i] = cmd(keys[i].target, keys[i].reg, values[i]);
    words[18] = cmd(0x201, 0x1070, input);
    words[24] = cmd(0x201, 0x1110, weight);
    words[31] = cmd(0x1001, 0x4020, output);
    words[45] = cmd(0x0001, 0x0000, 0);
    words[46] = cmd(0x0101, 0x0014, 0);
    words[47] = cmd(0x0041, 0x0000, 0);
    words[48] = cmd(0x0081, 0x0008, 0xD);
}

static int run_task(struct freerknpu_device *dev, uint32_t m, uint32_t n,
                    uint32_t k, const uint16_t *a, const uint16_t *w,
                    const struct freerknpu_weight *prepared, float *c) {
    uint32_t ai, ao;
    int rc = geometry(m, n, k, &ai, &ao);
    if (rc)
        return rc;
    if (prepared && (!prepared->valid || prepared->n != n || prepared->k != k))
        return -EINVAL;
    uint32_t input_handle = 0, weight_handle = 0, output_handle = 0;
    uint32_t command_handle = 0, input_address, weight_address, output_address,
             command_address, tag = ++dev->tag;
    uint8_t *input = NULL, *weight = NULL, *output = NULL;
    uint64_t words[RKFPGA_MAX_WORDS];

    if (prepared) {
        weight_handle = prepared->handle;
        weight_address = prepared->address;
    }
    if ((rc = alloc_bo(dev, m * ai * 2, &input_handle, &input_address)))
        goto out;
    if (!prepared &&
        (rc = alloc_bo(dev, ao * ai * 2, &weight_handle, &weight_address)))
        goto out;
    if ((rc = alloc_bo(dev, m * ao * 4, &output_handle, &output_address)))
        goto out;
    if ((rc = alloc_bo(dev, sizeof(words), &command_handle, &command_address)))
        goto out;
    input = malloc((size_t)m * ai * 2);
    output = malloc((size_t)m * ao * 4);
    if (!input || !output) {
        rc = -ENOMEM;
        goto out;
    }
    if ((rc = pack_input(input, m, k, ai, a)))
        goto out;
    if ((rc = write_bo(dev, input_handle, 0, input, m * ai * 2)))
        goto out;
    if (!prepared) {
        weight = malloc((size_t)ao * ai * 2);
        if (!weight) {
            rc = -ENOMEM;
            goto out;
        }
        if ((rc = pack_weight(weight, n, k, ai, ao, w)))
            goto out;
        if ((rc = write_bo(dev, weight_handle, 0, weight, ao * ai * 2)))
            goto out;
    }
    encode(words, m, ai, ao, input_address, weight_address, output_address);
    if ((rc = write_bo(dev, command_handle, 0, words, sizeof(words))))
        goto out;
    uint32_t tasks = 0;
    if ((rc = submit_bo(dev, command_handle, 45, tag, &tasks)))
        goto out;
    if ((rc = read_bo(dev, output_handle, 0, output, m * ao * 4)))
        goto out;
    for (uint32_t row = 0; row < m; ++row)
        for (uint32_t col = 0; col < n; ++col)
            memcpy(c + (size_t)row * n + col,
                   output + ((size_t)row * ao + col) * 4, sizeof(float));
out:
    free(input);
    free(weight);
    free(output);
    if (command_handle)
        (void)free_bo(dev, command_handle);
    if (output_handle)
        (void)free_bo(dev, output_handle);
    if (weight_handle && !prepared)
        (void)free_bo(dev, weight_handle);
    if (input_handle)
        (void)free_bo(dev, input_handle);
    return rc;
}

int freerknpu_matmul(struct freerknpu_device *dev, uint32_t m, uint32_t n,
                     uint32_t k, const uint16_t *a, const uint16_t *w,
                     float *c) {
    if (!dev || !a || !w || !c)
        return -EINVAL;
    pthread_mutex_lock(&dev->lock);
    int rc = run_task(dev, m, n, k, a, w, NULL, c);
    pthread_mutex_unlock(&dev->lock);
    return rc;
}

int freerknpu_weight_prepare(struct freerknpu_device *dev, uint32_t n,
                             uint32_t k, const uint16_t *w,
                             struct freerknpu_weight **out) {
    if (!dev || !w || !out)
        return -EINVAL;
    uint32_t ai, ao;
    int rc = geometry(1, n, k, &ai, &ao);
    if (rc)
        return rc;
    uint8_t *packed = malloc((size_t)ao * ai * 2);
    struct freerknpu_weight *weight = calloc(1, sizeof(*weight));
    if (!packed || !weight) {
        free(packed);
        free(weight);
        return -ENOMEM;
    }
    if ((rc = pack_weight(packed, n, k, ai, ao, w))) {
        free(packed);
        free(weight);
        return rc;
    }
    pthread_mutex_lock(&dev->lock);
    uint32_t handle = 0, address = 0;
    rc = alloc_bo(dev, ao * ai * 2, &handle, &address);
    if (!rc)
        rc = write_bo(dev, handle, 0, packed, ao * ai * 2);
    pthread_mutex_unlock(&dev->lock);
    if (rc) {
        if (handle)
            (void)free_bo(dev, handle);
        free(packed);
        free(weight);
        return rc;
    }
    weight->dev = dev;
    weight->handle = handle;
    weight->address = address;
    weight->n = n;
    weight->k = k;
    weight->ai = ai;
    weight->ao = ao;
    weight->packed = packed;
    weight->valid = 1;
    *out = weight;
    return 0;
}

void freerknpu_weight_free(struct freerknpu_device *dev,
                           struct freerknpu_weight *weight) {
    if (!weight)
        return;
    if (weight->valid && weight->dev == dev)
        (void)free_bo(dev, weight->handle);
    free(weight->packed);
    memset(weight, 0, sizeof(*weight));
    free(weight);
}

int freerknpu_matmul_prepared(struct freerknpu_device *dev, uint32_t m,
                              const uint16_t *a,
                              const struct freerknpu_weight *weight,
                              float *c) {
    if (!dev || !a || !weight || !weight->valid || !c)
        return -EINVAL;
    pthread_mutex_lock(&dev->lock);
    int rc = run_task(dev, m, weight->n, weight->k, a, NULL, weight, c);
    pthread_mutex_unlock(&dev->lock);
    return rc;
}
