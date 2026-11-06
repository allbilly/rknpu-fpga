// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Exact signed INT8 dot-product cell, parameterized by reduction width C.
//
// Numerical contract: each lane is a two's-complement 8x8 signed product.
// The 16-bit product is sign-extended and accumulated in a signed 32-bit
// integer.  There is no rounding, saturation, zero-point or bias handling in
// this cell; those belong to the surrounding CNA/CACC/DPU path.
//
// NVIDIA's NVDLA INT8 MAC uses signed 8x8 Booth multiplication
// (NV_NVDLA_CMAC_CORE_MAC_mul.v, cfg_is_int8 and the is_8bit Booth cases);
// this cell implements that same arithmetic contract directly.  It does not
// reuse the donor's FP16 alignment rows or its two-products-per-donor output
// packing, neither of which is part of the INT8 numerical contract.
// The reduction is an explicit binary adder tree so the OOC timing result
// describes the arithmetic rather than an accidental serial accumulator chain.
module rk_cmac_int8_cell #(
    parameter int unsigned ATOMIC_C = 32
) (
    input  logic [ATOMIC_C*8-1:0] data,
    input  logic [ATOMIC_C*8-1:0] weight,
    input  logic [ATOMIC_C-1:0] data_mask,
    input  logic [ATOMIC_C-1:0] weight_mask,
    output logic signed [31:0] result
);
    localparam int unsigned LEVELS = (ATOMIC_C > 1) ? $clog2(ATOMIC_C) : 0;
    localparam int unsigned LEAVES = 1 << LEVELS;

    // Heap-ordered binary tree: leaves are LEAVES .. 2*LEAVES-1, root is 1.
    wire signed [31:0] tree [0:2*LEAVES-1];

    initial if (ATOMIC_C == 0) $fatal(1, "ATOMIC_C must be nonzero");

    for (genvar i = 0; i < LEAVES; i = i + 1) begin: leaves
        if (i < ATOMIC_C) begin: active
            (* use_dsp = "yes" *) logic signed [15:0] product;
            // 8x8 -> 16-bit signed is exact for every operand pair,
            // including (-128) * (-128) = 16384.
            assign product = $signed(data[i*8 +: 8]) * $signed(weight[i*8 +: 8]);
            assign tree[LEAVES+i] = (data_mask[i] && weight_mask[i]) ?
                                    {{16{product[15]}}, product} : 32'sd0;
        end else begin: inactive
            assign tree[LEAVES+i] = 32'sd0;
        end
    end

    for (genvar i = LEAVES-1; i >= 1; i = i - 1) begin: nodes
        assign tree[i] = tree[2*i] + tree[2*i+1];
    end

    assign result = tree[1];
endmodule
