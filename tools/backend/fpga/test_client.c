/* End-to-end host test for the FPGA provider against a fake board service.
 *
 * No hardware, JTAG or DRM: the fake service implements the wire protocol and
 * evaluates the packed GEMM, so a pass proves the provider's packing, compact
 * encoder, transport and output extraction agree with an independent model.
 */
#include "freerknpu.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint16_t h16(float value) {
    _Float16 half = (_Float16)value;
    uint16_t bits;
    memcpy(&bits, &half, sizeof(bits));
    return bits;
}

static int check(const char *name, int m, int n, float *got, float *want) {
    for (int i = 0; i < m * n; ++i) {
        if (got[i] != want[i]) {
            fprintf(stderr, "%s: index %d got %.9g want %.9g\n", name, i,
                    (double)got[i], (double)want[i]);
            return -1;
        }
    }
    printf("%s: PASS (%d outputs)\n", name, m * n);
    return 0;
}

static int identity_case(struct freerknpu_device *dev, int m, int k, int n,
                         float scale, const char *name,
                         struct freerknpu_weight **prepared) {
    uint16_t *a = calloc((size_t)m * k, sizeof(*a));
    uint16_t *w = calloc((size_t)n * k, sizeof(*w));
    float *c = calloc((size_t)m * n, sizeof(*c));
    float *want = calloc((size_t)m * n, sizeof(*want));
    if (!a || !w || !c || !want) {
        fprintf(stderr, "%s: allocation failed\n", name);
        return 1;
    }
    for (int row = 0; row < m; ++row)
        for (int ch = 0; ch < k; ++ch)
            a[(size_t)row * k + ch] = h16(scale * (float)(ch + 1));
    for (int kernel = 0; kernel < n; ++kernel)
        for (int ch = 0; ch < k; ++ch)
            w[(size_t)kernel * k + ch] = ch == kernel ? h16(1.0f) : 0;
    for (int row = 0; row < m; ++row)
        for (int kernel = 0; kernel < n; ++kernel)
            want[(size_t)row * n + kernel] =
                kernel < k ? scale * (float)(kernel + 1) : 0.0f;

    int rc;
    if (prepared) {
        if (!*prepared) {
            rc = freerknpu_weight_prepare(dev, (uint32_t)n, (uint32_t)k, w,
                                          prepared);
            if (rc) {
                fprintf(stderr, "%s: weight_prepare %d\n", name, rc);
                return 1;
            }
        }
        rc = freerknpu_matmul_prepared(dev, (uint32_t)m, a, *prepared, c);
    } else {
        rc = freerknpu_matmul(dev, (uint32_t)m, (uint32_t)n, (uint32_t)k, a, w, c);
    }
    if (rc) {
        fprintf(stderr, "%s: matmul %d\n", name, rc);
        return 1;
    }
    int failed = check(name, m, n, c, want) != 0;
    free(a);
    free(w);
    free(c);
    free(want);
    return failed;
}

int main(int argc, char **argv) {
    const char *driver = argc > 1 ? argv[1] : "rknpu-fpga";
    struct freerknpu_device *dev = NULL;
    int rc = freerknpu_open(&dev, driver);
    if (rc) {
        fprintf(stderr, "open: %d\n", rc);
        return 2;
    }
    int failed = 0;
    if (getenv("RKFPGA_CACHE_STRESS")) {
        /* Four 256 KiB weights leave no workspace in the DDR aperture. */
        struct freerknpu_weight *weights[4] = {0};
        for (int i = 0; i < 4; ++i)
            failed |= identity_case(dev, 1, 4096, 32, 0.25f, "fill", &weights[i]);
        failed |= identity_case(dev, 1, 4096, 32, -0.25f, "reload", &weights[0]);
        for (int i = 0; i < 4; ++i)
            freerknpu_weight_free(dev, weights[i]);
        freerknpu_close(dev);
        return failed;
    }
    failed |= identity_case(dev, 1, 32, 16, 1.0f, "m1_n16_k32", NULL);
    failed |= identity_case(dev, 1, 32, 16, 2.0f, "m1_n16_k32_changed_input", NULL);
    failed |= identity_case(dev, 2, 64, 32, 1.0f, "m2_n32_k64", NULL);

    struct freerknpu_weight *prepared = NULL;
    failed |= identity_case(dev, 1, 32, 16, 1.0f, "prepared_first", &prepared);
    failed |= identity_case(dev, 1, 32, 16, 1.0f, "prepared_reuse", &prepared);
    freerknpu_weight_free(dev, prepared);

    uint16_t a[32] = {0}, w[64 * 32] = {0};
    float c[64] = {0};
    const char *tiled = getenv("RKFPGA_TILED");
    rc = freerknpu_matmul(dev, 1, 64, 32, a, w, c);
    if (tiled && strcmp(tiled, "1") == 0) {
        failed |= identity_case(dev, 1, 64, 32, -0.125f, "signed_fraction", NULL);
        printf("n64_k32_tiled: %s (%d)\n", rc == 0 ? "PASS" : "FAIL", rc);
        failed |= rc != 0;
    } else {
        printf("compact_rejects_n_below_k: %s (%d)\n",
               rc == -22 ? "PASS" : "FAIL", rc);
        failed |= rc != -22;
    }

    if (tiled && strcmp(tiled, "1") == 0) {
        failed |= identity_case(dev, 1, 4096, 32, 1.0f, "m1_n32_k4096", NULL);
        failed |= identity_case(dev, 2, 64, 96, 1.0f, "m2_n96_k64_split_n", NULL);
        failed |= identity_case(dev, 512, 32, 64, 1.0f, "m512_n32_k64", NULL);
        failed |= identity_case(dev, 1, 33, 37, 1.0f, "m1_n37_k33_padded", NULL);
        struct freerknpu_weight *split = NULL;
        failed |= identity_case(dev, 1, 64, 80, 1.0f, "prepared_n80_k64", &split);
        failed |= identity_case(dev, 1, 64, 80, 2.0f, "prepared_n80_k64_reuse", &split);
        freerknpu_weight_free(dev, split);
    }

    freerknpu_close(dev);
    printf(failed ? "RESULT: FAIL\n" : "RESULT: PASS\n");
    return failed ? 1 : 0;
}
